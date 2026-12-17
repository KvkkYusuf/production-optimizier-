"""Read-only OT protocol adapters (MQTT/OPC UA), store-and-forward buffer, and retry forwarder."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol, Self

from carpet_planner.integrations.telemetry_reconciliation import (
    ALLOWED_TELEMETRY_EVENT_TYPES,
    ALLOWED_TELEMETRY_QUALITY_CODES,
    MAX_RAW_PAYLOAD_BYTES,
    REQUIRED_VALUE_EVENT_TYPES,
    TelemetryRecordInput,
    _find_forbidden_payload_keys,
)

MQTT_TOPIC_TEMPLATE = "ot/v1/{site_code}/{machine_code}/{event_type}"
READ_ONLY_PROTOCOL_MODE = "read_only"

_WRITE_INTENT_TOKENS = frozenset(
    {"cmd", "command", "write", "set", "control", "actuate", "plc_write"}
)
_WRITE_PAYLOAD_KEYS = frozenset({"command", "write", "setpoint", "plc_command"})
_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class ReadOnlyViolationError(ValueError):
    """Raised whenever an OT message or adapter attempts a write/command/control operation."""


class ProtocolFormatError(ValueError):
    """Raised when an MQTT or OPC UA telemetry message violates the read-only contract."""


class BufferOverflowError(RuntimeError):
    """Raised when the edge store-and-forward buffer is full under reject_new policy."""


class TransientTransportError(RuntimeError):
    """Raised when the upstream HTTP/DMZ transport encounters a transient failure."""


class RejectedItemProtocol(Protocol):
    """Structural interface for rejected batch items returned by the server."""

    @property
    def index(self) -> int: ...

    @property
    def machine_code(self) -> str: ...

    @property
    def reasons(self) -> Sequence[str]: ...


class BatchResultProtocol(Protocol):
    """Structural interface for batch ingestion responses (decoupled from telemetry_service)."""

    @property
    def accepted_count(self) -> int: ...

    @property
    def duplicate_count(self) -> int: ...

    @property
    def rejected(self) -> Sequence[RejectedItemProtocol]: ...


BatchTransport = Callable[[Sequence[TelemetryRecordInput]], BatchResultProtocol]


@dataclass(frozen=True)
class DeadLetterEntry:
    """Single rejected telemetry record parked in the edge dead-letter table."""

    id: int
    failed_at_utc: datetime
    machine_code: str
    reasons: tuple[str, ...]
    record: TelemetryRecordInput


@dataclass(frozen=True)
class FlushCycleResult:
    """Outcome of a single store-and-forward flush attempt."""

    connected: bool
    attempted: int
    accepted: int
    duplicates: int
    dead_lettered: int
    deferred: int
    backoff_seconds: float


@dataclass(frozen=True)
class GatewayHealthSnapshot:
    """Point-in-time operational health of the edge gateway forwarder."""

    connection_state: Literal["connected", "disconnected", "degraded"]
    buffered_count: int
    dead_letter_count: int
    consecutive_failures: int
    last_success_at_utc: datetime | None
    last_error: str | None
    total_sent: int
    total_duplicates: int
    total_dead_lettered: int


def _format_utc_key(dt: datetime) -> str:
    utc_dt = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def _parse_iso_utc(raw: Any, *, field_name: str) -> datetime:
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip())
        except ValueError as exc:
            raise ProtocolFormatError(f"{field_name} must be a valid ISO-8601 timestamp.") from exc
    else:
        raise ProtocolFormatError(f"{field_name} is required and must be an ISO-8601 timestamp.")

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ProtocolFormatError(f"{field_name} must include an explicit timezone offset.")
    return dt.astimezone(UTC)


def _parse_optional_decimal(raw: Any, *, field_name: str = "value") -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ProtocolFormatError(f"{field_name} cannot be a boolean.")
    try:
        dec = raw if isinstance(raw, Decimal) else Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ProtocolFormatError(f"{field_name} must be numeric.") from exc
    if not dec.is_finite():
        raise ProtocolFormatError(f"{field_name} must be finite.")
    return dec


def _parse_optional_sequence_no(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ProtocolFormatError("sequence_no must be a non-negative integer.")
    return int(raw)


def _require_non_empty_str(raw: Any, *, field_name: str, max_len: int) -> str:
    if not isinstance(raw, str):
        raise ProtocolFormatError(f"{field_name} must be a non-empty string.")
    stripped = raw.strip()
    if not stripped or len(stripped) > max_len:
        raise ProtocolFormatError(f"{field_name} must be between 1 and {max_len} characters.")
    return stripped


def _parse_optional_unit(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ProtocolFormatError("unit must be a string.")
    stripped = raw.strip()
    if not stripped:
        return None
    if len(stripped) > 30:
        raise ProtocolFormatError("unit must be at most 30 characters.")
    return stripped


def _validate_measurement_unit(
    event_type: str, event_value: Decimal | None, unit: str | None
) -> None:
    if event_type in REQUIRED_VALUE_EVENT_TYPES:
        if event_value is None:
            raise ProtocolFormatError(
                f"value is required for measurement event_type '{event_type}'."
            )
        if unit is None:
            raise ProtocolFormatError(
                f"unit is required for measurement event_type '{event_type}'."
            )
    elif event_value is not None and unit is None:
        raise ProtocolFormatError("unit is required whenever value is provided.")


def parse_mqtt_telemetry_message(
    topic: str,
    payload_bytes: bytes | str,
) -> tuple[str, TelemetryRecordInput]:
    """Parse and validate a read-only MQTT message following ot/v1/{site}/{machine}/{event}."""
    segments = [seg.strip() for seg in topic.split("/")]
    for seg in segments:
        if seg.lower() in _WRITE_INTENT_TOKENS:
            raise ReadOnlyViolationError(
                f"Write/command MQTT topic segment '{seg}' is forbidden in read-only mode."
            )

    if len(segments) != 5 or segments[0] != "ot" or segments[1] != "v1":
        raise ProtocolFormatError(
            f"MQTT topic must match '{MQTT_TOPIC_TEMPLATE}'."
        )

    site_code, machine_code, event_type = segments[2], segments[3], segments[4]
    if not _CODE_RE.match(site_code):
        raise ProtocolFormatError("MQTT topic site_code is invalid.")
    if not _CODE_RE.match(machine_code):
        raise ProtocolFormatError("MQTT topic machine_code is invalid.")
    if event_type not in ALLOWED_TELEMETRY_EVENT_TYPES:
        raise ProtocolFormatError(f"Unsupported MQTT event_type '{event_type}'.")

    if isinstance(payload_bytes, bytes):
        if len(payload_bytes) > MAX_RAW_PAYLOAD_BYTES:
            raise ProtocolFormatError(
                f"MQTT payload exceeds maximum size ({MAX_RAW_PAYLOAD_BYTES} bytes)."
            )
        try:
            payload_text = payload_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolFormatError("MQTT payload must be valid UTF-8 JSON.") from exc
    else:
        payload_text = payload_bytes
        if len(payload_text.encode("utf-8")) > MAX_RAW_PAYLOAD_BYTES:
            raise ProtocolFormatError(
                f"MQTT payload exceeds maximum size ({MAX_RAW_PAYLOAD_BYTES} bytes)."
            )

    try:
        parsed = json.loads(payload_text)
    except json.JSONDecodeError as exc:
        raise ProtocolFormatError("MQTT payload must be valid JSON.") from exc

    if not isinstance(parsed, dict):
        raise ProtocolFormatError("MQTT payload must be a JSON object.")

    for key in parsed:
        if str(key).strip().lower() in _WRITE_PAYLOAD_KEYS:
            raise ReadOnlyViolationError(
                f"Write/command key '{key}' is forbidden in read-only MQTT telemetry."
            )
    if str(parsed.get("direction", "")).strip().lower() == "write":
        raise ReadOnlyViolationError("Write direction is forbidden in read-only MQTT telemetry.")

    if _find_forbidden_payload_keys(parsed):
        raise ProtocolFormatError("MQTT payload contains forbidden credential/secret keys.")

    occurred_at = _parse_iso_utc(parsed.get("occurred_at"), field_name="occurred_at")
    quality_code = _require_non_empty_str(
        parsed.get("quality_code"), field_name="quality_code", max_len=30
    )
    if quality_code not in ALLOWED_TELEMETRY_QUALITY_CODES:
        raise ProtocolFormatError(f"Unsupported quality_code '{quality_code}'.")

    gateway_id = _require_non_empty_str(
        parsed.get("gateway_id"), field_name="gateway_id", max_len=80
    )
    event_value = _parse_optional_decimal(parsed.get("value"))
    unit = _parse_optional_unit(parsed.get("unit"))
    _validate_measurement_unit(event_type, event_value, unit)
    sequence_no = _parse_optional_sequence_no(parsed.get("sequence_no"))

    raw_provenance: dict[str, Any] = {
        "protocol": "mqtt",
        "topic": topic,
        "gateway_id": gateway_id,
    }
    if sequence_no is not None:
        raw_provenance["sequence_no"] = sequence_no
    if isinstance(parsed.get("tag_id"), str) and parsed["tag_id"].strip():
        raw_provenance["tag_id"] = parsed["tag_id"].strip()[:120]

    record = TelemetryRecordInput(
        machine_code=machine_code,
        event_type=event_type,
        occurred_at=occurred_at,
        source_type="mqtt_gateway",
        quality_code=quality_code,
        event_value=event_value,
        unit=unit,
        raw_payload=raw_provenance,
        gateway_id=gateway_id,
        sequence_no=sequence_no,
    )
    return site_code, record


def _map_opc_ua_status_code(raw_status: Any) -> str:
    status_str = _require_non_empty_str(raw_status, field_name="status_code", max_len=80)
    lowered = status_str.lower()
    if lowered == "good" or lowered.startswith("good"):
        return "good"
    if lowered.startswith("uncertain"):
        return "uncertain"
    if lowered.startswith("bad"):
        return "bad"
    raise ProtocolFormatError(f"Unsupported OPC UA status_code '{status_str}'.")


def normalize_opc_ua_reading(
    reading: Mapping[str, Any],
) -> tuple[str, TelemetryRecordInput]:
    """Validate and normalize a read-only OPC UA node reading into a TelemetryRecordInput."""
    operation = str(reading.get("operation", "read")).strip().lower()
    if operation != "read":
        raise ReadOnlyViolationError(
            f"OPC UA operation '{operation}' is forbidden; only 'read' is permitted."
        )
    access_level = str(reading.get("access_level", "current_read")).strip().lower()
    if "write" in access_level:
        raise ReadOnlyViolationError(
            f"OPC UA access_level '{access_level}' permits writing and is rejected."
        )
    if _find_forbidden_payload_keys(reading):
        raise ProtocolFormatError("OPC UA reading contains forbidden credential/secret keys.")

    site_code = _require_non_empty_str(reading.get("site_code"), field_name="site_code", max_len=80)
    if not _CODE_RE.match(site_code):
        raise ProtocolFormatError("OPC UA site_code is invalid.")
    machine_code = _require_non_empty_str(
        reading.get("machine_code"), field_name="machine_code", max_len=80
    )
    if not _CODE_RE.match(machine_code):
        raise ProtocolFormatError("OPC UA machine_code is invalid.")

    node_id = _require_non_empty_str(reading.get("node_id"), field_name="node_id", max_len=200)
    event_type = _require_non_empty_str(
        reading.get("event_type"), field_name="event_type", max_len=40
    )
    if event_type not in ALLOWED_TELEMETRY_EVENT_TYPES:
        raise ProtocolFormatError(f"Unsupported OPC UA event_type '{event_type}'.")

    gateway_id = _require_non_empty_str(
        reading.get("gateway_id"), field_name="gateway_id", max_len=80
    )
    occurred_at = _parse_iso_utc(
        reading.get("source_timestamp"), field_name="source_timestamp"
    )
    raw_status = _require_non_empty_str(
        reading.get("status_code"), field_name="status_code", max_len=80
    )
    quality_code = _map_opc_ua_status_code(raw_status)
    event_value = _parse_optional_decimal(reading.get("value"))
    unit = _parse_optional_unit(reading.get("unit"))
    _validate_measurement_unit(event_type, event_value, unit)
    sequence_no = _parse_optional_sequence_no(reading.get("sequence_no"))

    raw_provenance: dict[str, Any] = {
        "protocol": "opc_ua",
        "node_id": node_id,
        "status_code": raw_status,
        "gateway_id": gateway_id,
    }
    if sequence_no is not None:
        raw_provenance["sequence_no"] = sequence_no

    record = TelemetryRecordInput(
        machine_code=machine_code,
        event_type=event_type,
        occurred_at=occurred_at,
        source_type="opc_ua_gateway",
        quality_code=quality_code,
        event_value=event_value,
        unit=unit,
        raw_payload=raw_provenance,
        gateway_id=gateway_id,
        sequence_no=sequence_no,
    )
    return site_code, record


def _serialize_record(record: TelemetryRecordInput) -> str:
    payload: dict[str, Any] = {
        "machine_code": record.machine_code,
        "event_type": record.event_type,
        "occurred_at": _format_utc_key(record.occurred_at),
        "source_type": record.source_type,
        "quality_code": record.quality_code,
        "event_value": str(record.event_value) if record.event_value is not None else None,
        "unit": record.unit,
        "raw_payload": record.raw_payload,
        "gateway_id": record.gateway_id,
        "sequence_no": record.sequence_no,
    }
    return json.dumps(payload, separators=(",", ":"))


def _deserialize_record(raw_json: str) -> TelemetryRecordInput:
    data = json.loads(raw_json)
    return TelemetryRecordInput(
        machine_code=str(data["machine_code"]),
        event_type=str(data["event_type"]),
        occurred_at=datetime.fromisoformat(str(data["occurred_at"])).astimezone(UTC),
        source_type=str(data["source_type"]),
        quality_code=str(data["quality_code"]),
        event_value=Decimal(str(data["event_value"])) if data.get("event_value") is not None else None,
        unit=str(data["unit"]) if data.get("unit") is not None else None,
        raw_payload=data.get("raw_payload"),
        gateway_id=str(data["gateway_id"]) if data.get("gateway_id") is not None else None,
        sequence_no=int(data["sequence_no"]) if data.get("sequence_no") is not None else None,
    )


class EdgeTelemetryBuffer:
    """Crash-safe SQLite-backed store-and-forward queue for read-only OT telemetry."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        *,
        max_buffered_records: int = 10_000,
        overflow_policy: Literal["reject_new", "drop_oldest"] = "reject_new",
    ) -> None:
        if max_buffered_records < 1:
            raise ValueError("max_buffered_records must be >= 1.")
        self._max_buffered_records = max_buffered_records
        self._overflow_policy = overflow_policy
        target = str(path)
        self._conn = sqlite3.connect(target)
        if target != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS buffered_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedup_key TEXT UNIQUE NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    enqueued_at_utc TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    next_retry_at_utc TEXT NOT NULL,
                    record_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_buffered_due
                ON buffered_events (next_retry_at_utc, occurred_at_utc, id)
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dead_letter_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    failed_at_utc TEXT NOT NULL,
                    machine_code TEXT NOT NULL,
                    reasons_json TEXT NOT NULL,
                    record_json TEXT NOT NULL
                )
                """
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    def enqueue(
        self,
        record: TelemetryRecordInput,
        *,
        now_utc: datetime | None = None,
    ) -> Literal["enqueued", "duplicate", "dropped_oldest_and_enqueued"]:
        """Persist a telemetry record in the edge buffer with deduplication and bounded size."""
        occ_key = _format_utc_key(record.occurred_at)
        dedup_key = f"{record.machine_code}|{record.event_type}|{occ_key}|{record.source_type}"
        now_key = _format_utc_key(now_utc if now_utc is not None else datetime.now(UTC))
        record_json = _serialize_record(record)

        with self._conn:
            existing = self._conn.execute(
                "SELECT 1 FROM buffered_events WHERE dedup_key = ?",
                (dedup_key,),
            ).fetchone()
            if existing is not None:
                return "duplicate"

            row = self._conn.execute("SELECT COUNT(*) FROM buffered_events").fetchone()
            current_count = int(row[0]) if row is not None else 0
            dropped = False
            if current_count >= self._max_buffered_records:
                if self._overflow_policy == "reject_new":
                    raise BufferOverflowError(
                        f"Edge buffer reached capacity ({self._max_buffered_records})."
                    )
                self._conn.execute(
                    """
                    DELETE FROM buffered_events
                    WHERE id = (
                        SELECT id FROM buffered_events
                        ORDER BY occurred_at_utc ASC, id ASC
                        LIMIT 1
                    )
                    """
                )
                dropped = True

            self._conn.execute(
                """
                INSERT INTO buffered_events (
                    dedup_key, occurred_at_utc, enqueued_at_utc,
                    attempt_count, next_retry_at_utc, record_json
                ) VALUES (?, ?, ?, 0, ?, ?)
                """,
                (dedup_key, occ_key, now_key, now_key, record_json),
            )
        return "dropped_oldest_and_enqueued" if dropped else "enqueued"

    def peek_due(
        self,
        limit: int,
        *,
        now_utc: datetime,
    ) -> list[tuple[int, TelemetryRecordInput]]:
        """Return buffered records eligible for delivery at or before now_utc."""
        effective_limit = max(1, min(limit, 500))
        now_key = _format_utc_key(now_utc)
        rows = self._conn.execute(
            """
            SELECT id, record_json
            FROM buffered_events
            WHERE next_retry_at_utc <= ?
            ORDER BY occurred_at_utc ASC, id ASC
            LIMIT ?
            """,
            (now_key, effective_limit),
        ).fetchall()
        return [(int(row_id), _deserialize_record(str(raw_json))) for row_id, raw_json in rows]

    def ack_ids(self, row_ids: Sequence[int]) -> None:
        """Delete buffered records that were accepted or deduplicated upstream."""
        if not row_ids:
            return
        placeholders = ",".join("?" for _ in row_ids)
        with self._conn:
            self._conn.execute(
                f"DELETE FROM buffered_events WHERE id IN ({placeholders})",
                tuple(row_ids),
            )

    def schedule_retry(
        self,
        row_ids: Sequence[int],
        *,
        next_retry_at_utc: datetime,
    ) -> None:
        """Defer buffered records after a transient connection failure."""
        if not row_ids:
            return
        next_key = _format_utc_key(next_retry_at_utc)
        placeholders = ",".join("?" for _ in row_ids)
        with self._conn:
            self._conn.execute(
                f"""
                UPDATE buffered_events
                SET attempt_count = attempt_count + 1,
                    next_retry_at_utc = ?
                WHERE id IN ({placeholders})
                """,
                (next_key, *row_ids),
            )

    def move_to_dead_letter(
        self,
        row_id: int,
        *,
        machine_code: str,
        reasons: Sequence[str],
        now_utc: datetime,
    ) -> None:
        """Move a permanently rejected record out of the retry queue into dead_letter_events."""
        now_key = _format_utc_key(now_utc)
        with self._conn:
            row = self._conn.execute(
                "SELECT record_json FROM buffered_events WHERE id = ?",
                (row_id,),
            ).fetchone()
            if row is None:
                return
            self._conn.execute(
                """
                INSERT INTO dead_letter_events (
                    failed_at_utc, machine_code, reasons_json, record_json
                ) VALUES (?, ?, ?, ?)
                """,
                (now_key, machine_code, json.dumps(list(reasons)), str(row[0])),
            )
            self._conn.execute("DELETE FROM buffered_events WHERE id = ?", (row_id,))

    def counts(self) -> tuple[int, int]:
        """Return (buffered_count, dead_letter_count)."""
        buf_row = self._conn.execute("SELECT COUNT(*) FROM buffered_events").fetchone()
        dl_row = self._conn.execute("SELECT COUNT(*) FROM dead_letter_events").fetchone()
        return (
            int(buf_row[0]) if buf_row is not None else 0,
            int(dl_row[0]) if dl_row is not None else 0,
        )

    def list_dead_letters(self, limit: int = 100) -> list[DeadLetterEntry]:
        """List recent dead-letter records for diagnostic inspection."""
        effective_limit = max(1, min(limit, 500))
        rows = self._conn.execute(
            """
            SELECT id, failed_at_utc, machine_code, reasons_json, record_json
            FROM dead_letter_events
            ORDER BY id DESC
            LIMIT ?
            """,
            (effective_limit,),
        ).fetchall()
        return [
            DeadLetterEntry(
                id=int(row_id),
                failed_at_utc=datetime.fromisoformat(str(failed_at)).astimezone(UTC),
                machine_code=str(machine_code),
                reasons=tuple(str(r) for r in json.loads(str(reasons_json))),
                record=_deserialize_record(str(record_json)),
            )
            for row_id, failed_at, machine_code, reasons_json, record_json in rows
        ]


class GatewayForwarder:
    """Store-and-forward batch sender with exponential backoff and dead-letter isolation."""

    def __init__(
        self,
        buffer: EdgeTelemetryBuffer,
        transport: BatchTransport,
        *,
        batch_size: int = 100,
        base_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 300.0,
    ) -> None:
        if batch_size < 1 or batch_size > 500:
            raise ValueError("batch_size must be between 1 and 500.")
        if base_backoff_seconds <= 0 or max_backoff_seconds < base_backoff_seconds:
            raise ValueError("Invalid backoff configuration.")
        self._buffer = buffer
        self._transport = transport
        self._batch_size = batch_size
        self._base_backoff_seconds = base_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds
        self._connection_state: Literal["connected", "disconnected", "degraded"] = "connected"
        self._consecutive_failures = 0
        self._next_allowed_attempt_at_utc: datetime | None = None
        self._last_success_at_utc: datetime | None = None
        self._last_error: str | None = None
        self._total_sent = 0
        self._total_duplicates = 0
        self._total_dead_lettered = 0

    def flush_once(self, *, now_utc: datetime | None = None) -> FlushCycleResult:
        """Attempt one batch upload of due buffered events."""
        clock = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
        if (
            self._next_allowed_attempt_at_utc is not None
            and clock < self._next_allowed_attempt_at_utc
        ):
            return FlushCycleResult(
                connected=False,
                attempted=0,
                accepted=0,
                duplicates=0,
                dead_lettered=0,
                deferred=0,
                backoff_seconds=0.0,
            )

        due = self._buffer.peek_due(self._batch_size, now_utc=clock)
        if not due:
            return FlushCycleResult(
                connected=self._connection_state != "disconnected",
                attempted=0,
                accepted=0,
                duplicates=0,
                dead_lettered=0,
                deferred=0,
                backoff_seconds=0.0,
            )

        row_ids = [row_id for row_id, _ in due]
        records = [rec for _, rec in due]

        try:
            result = self._transport(records)
        except (ConnectionError, TimeoutError, TransientTransportError) as exc:
            self._consecutive_failures += 1
            backoff = min(
                self._base_backoff_seconds * (2.0 ** (self._consecutive_failures - 1)),
                self._max_backoff_seconds,
            )
            next_retry = clock + timedelta(seconds=backoff)
            self._next_allowed_attempt_at_utc = next_retry
            self._buffer.schedule_retry(
                row_ids,
                next_retry_at_utc=next_retry,
            )
            self._connection_state = "disconnected"
            self._last_error = f"{type(exc).__name__}: {str(exc)[:160]}"
            return FlushCycleResult(
                connected=False,
                attempted=len(due),
                accepted=0,
                duplicates=0,
                dead_lettered=0,
                deferred=len(due),
                backoff_seconds=backoff,
            )

        self._consecutive_failures = 0
        self._next_allowed_attempt_at_utc = None
        self._last_success_at_utc = clock
        self._last_error = None

        rejected_by_idx: dict[int, tuple[str, tuple[str, ...]]] = {}
        for rej in result.rejected:
            if 0 <= rej.index < len(due):
                rejected_by_idx[rej.index] = (rej.machine_code, tuple(rej.reasons))

        ack_list: list[int] = []
        for idx, (row_id, rec) in enumerate(due):
            rej_info = rejected_by_idx.get(idx)
            if rej_info is not None:
                self._buffer.move_to_dead_letter(
                    row_id,
                    machine_code=rej_info[0] or rec.machine_code,
                    reasons=rej_info[1],
                    now_utc=clock,
                )
            else:
                ack_list.append(row_id)

        self._buffer.ack_ids(ack_list)
        self._total_sent += result.accepted_count
        self._total_duplicates += result.duplicate_count
        dead_lettered_now = len(rejected_by_idx)
        self._total_dead_lettered += dead_lettered_now

        _, total_dl = self._buffer.counts()
        self._connection_state = "degraded" if total_dl > 0 else "connected"

        return FlushCycleResult(
            connected=True,
            attempted=len(due),
            accepted=result.accepted_count,
            duplicates=result.duplicate_count,
            dead_lettered=dead_lettered_now,
            deferred=0,
            backoff_seconds=0.0,
        )

    def flush_all(
        self,
        *,
        now_utc: datetime | None = None,
        max_batches: int = 20,
    ) -> list[FlushCycleResult]:
        """Drain multiple due batches after reconnect until empty, disconnected, or limit hit."""
        results: list[FlushCycleResult] = []
        for _ in range(max_batches):
            cycle = self.flush_once(now_utc=now_utc)
            if cycle.attempted == 0:
                break
            results.append(cycle)
            if not cycle.connected:
                break
        return results

    def health(self) -> GatewayHealthSnapshot:
        """Return an immutable snapshot of current buffer and connection health."""
        buffered_count, dead_letter_count = self._buffer.counts()
        return GatewayHealthSnapshot(
            connection_state=self._connection_state,
            buffered_count=buffered_count,
            dead_letter_count=dead_letter_count,
            consecutive_failures=self._consecutive_failures,
            last_success_at_utc=self._last_success_at_utc,
            last_error=self._last_error,
            total_sent=self._total_sent,
            total_duplicates=self._total_duplicates,
            total_dead_lettered=self._total_dead_lettered,
        )
