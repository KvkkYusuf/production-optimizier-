"""Unit tests for Phase 8 read-only MQTT/OPC UA adapters and store-and-forward buffer."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from carpet_planner.integrations.ot_gateway import (
    BufferOverflowError,
    EdgeTelemetryBuffer,
    GatewayForwarder,
    ProtocolFormatError,
    ReadOnlyViolationError,
    TransientTransportError,
    normalize_opc_ua_reading,
    parse_mqtt_telemetry_message,
)
from carpet_planner.integrations.telemetry_reconciliation import TelemetryRecordInput
from carpet_planner.integrations.telemetry_service import (
    RejectedTelemetryItem,
    TelemetryBatchResult,
)


def test_parse_mqtt_telemetry_message_valid_and_read_only_guards() -> None:
    payload = json.dumps(
        {
            "occurred_at": "2026-12-16T10:15:30+03:00",
            "quality_code": "good",
            "gateway_id": "gw-loom-01",
            "value": "420.5",
            "unit": "rpm",
            "sequence_no": 42,
            "tag_id": "DB10.DBD4",
        }
    ).encode("utf-8")

    site_code, rec = parse_mqtt_telemetry_message("ot/v1/SITE_A/L01/speed_reading", payload)
    assert site_code == "SITE_A"
    assert rec.machine_code == "L01"
    assert rec.event_type == "speed_reading"
    assert rec.source_type == "mqtt_gateway"
    assert rec.quality_code == "good"
    assert rec.event_value == Decimal("420.5")
    assert rec.unit == "rpm"
    assert rec.gateway_id == "gw-loom-01"
    assert rec.sequence_no == 42
    assert rec.occurred_at == datetime(2026, 12, 16, 7, 15, 30, tzinfo=UTC)
    assert rec.raw_payload is not None
    assert rec.raw_payload["protocol"] == "mqtt"

    # Write/command topic or payload must raise ReadOnlyViolationError
    with pytest.raises(ReadOnlyViolationError):
        parse_mqtt_telemetry_message("ot/v1/SITE_A/L01/cmd", b'{"occurred_at":"2026-12-16T10:00:00Z"}')

    with pytest.raises(ReadOnlyViolationError):
        parse_mqtt_telemetry_message(
            "ot/v1/SITE_A/L01/heartbeat",
            json.dumps(
                {
                    "occurred_at": "2026-12-16T10:00:00Z",
                    "quality_code": "good",
                    "gateway_id": "gw-1",
                    "plc_command": "START",
                }
            ),
        )

    # Malformed topic, missing timezone, missing unit, or secret keys raise ProtocolFormatError
    with pytest.raises(ProtocolFormatError):
        parse_mqtt_telemetry_message("bad/topic", b"{}")

    with pytest.raises(ProtocolFormatError):
        parse_mqtt_telemetry_message(
            "ot/v1/SITE_A/L01/speed_reading",
            json.dumps(
                {
                    "occurred_at": "2026-12-16T10:00:00",  # naive
                    "quality_code": "good",
                    "gateway_id": "gw-1",
                    "value": 100,
                    "unit": "rpm",
                }
            ),
        )

    with pytest.raises(ProtocolFormatError):
        parse_mqtt_telemetry_message(
            "ot/v1/SITE_A/L01/energy_kwh",
            json.dumps(
                {
                    "occurred_at": "2026-12-16T10:00:00Z",
                    "quality_code": "good",
                    "gateway_id": "gw-1",
                    "value": 12.5,
                    # missing unit
                }
            ),
        )

    with pytest.raises(ProtocolFormatError):
        parse_mqtt_telemetry_message(
            "ot/v1/SITE_A/L01/heartbeat",
            json.dumps(
                {
                    "occurred_at": "2026-12-16T10:00:00Z",
                    "quality_code": "good",
                    "gateway_id": "gw-1",
                    "broker_password": "secret",
                }
            ),
        )


def test_normalize_opc_ua_reading_status_mapping_and_read_only_guard() -> None:
    good_site, good_rec = normalize_opc_ua_reading(
        {
            "site_code": "SITE_A",
            "machine_code": "L02",
            "node_id": "ns=2;s=Loom2.EnergyKwh",
            "event_type": "energy_kwh",
            "source_timestamp": "2026-12-16T11:00:00Z",
            "status_code": "Good",
            "value": "88.25",
            "unit": "kWh",
            "gateway_id": "opc-gw-1",
            "sequence_no": 7,
            "operation": "read",
            "access_level": "CurrentRead",
        }
    )
    assert good_site == "SITE_A"
    assert good_rec.source_type == "opc_ua_gateway"
    assert good_rec.quality_code == "good"
    assert good_rec.event_value == Decimal("88.25")

    _, uncertain_rec = normalize_opc_ua_reading(
        {
            "site_code": "SITE_A",
            "machine_code": "L02",
            "node_id": "ns=2;s=Loom2.State",
            "event_type": "status_change",
            "source_timestamp": "2026-12-16T11:01:00Z",
            "status_code": "UncertainLastUsableValue",
            "gateway_id": "opc-gw-1",
        }
    )
    assert uncertain_rec.quality_code == "uncertain"

    _, bad_rec = normalize_opc_ua_reading(
        {
            "site_code": "SITE_A",
            "machine_code": "L02",
            "node_id": "ns=2;s=Loom2.Fault",
            "event_type": "downtime_signal",
            "source_timestamp": "2026-12-16T11:02:00Z",
            "status_code": "BadSensorFailure",
            "gateway_id": "opc-gw-1",
        }
    )
    assert bad_rec.quality_code == "bad"

    with pytest.raises(ReadOnlyViolationError):
        normalize_opc_ua_reading(
            {
                "site_code": "SITE_A",
                "machine_code": "L02",
                "node_id": "ns=2;s=Loom2.Start",
                "event_type": "status_change",
                "source_timestamp": "2026-12-16T11:02:00Z",
                "status_code": "Good",
                "gateway_id": "opc-gw-1",
                "operation": "write",
            }
        )

    with pytest.raises(ReadOnlyViolationError):
        normalize_opc_ua_reading(
            {
                "site_code": "SITE_A",
                "machine_code": "L02",
                "node_id": "ns=2;s=Loom2.Speed",
                "event_type": "heartbeat",
                "source_timestamp": "2026-12-16T11:02:00Z",
                "status_code": "Good",
                "gateway_id": "opc-gw-1",
                "access_level": "CurrentReadWrite",
            }
        )


def test_edge_buffer_sqlite_persistence_dedup_and_overflow_policies(tmp_path: Path) -> None:
    db_file = tmp_path / "edge_buffer.sqlite"
    t0 = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

    r1 = TelemetryRecordInput("L01", "heartbeat", t0, "mqtt_gateway", "good", gateway_id="gw-1")
    r2 = TelemetryRecordInput(
        "L01", "heartbeat", t0 + timedelta(seconds=10), "mqtt_gateway", "good", gateway_id="gw-1"
    )
    r3 = TelemetryRecordInput(
        "L01", "heartbeat", t0 + timedelta(seconds=20), "mqtt_gateway", "good", gateway_id="gw-1"
    )

    with EdgeTelemetryBuffer(db_file, max_buffered_records=2, overflow_policy="reject_new") as buf:
        assert buf.enqueue(r1, now_utc=t0) == "enqueued"
        assert buf.enqueue(r1, now_utc=t0) == "duplicate"
        assert buf.enqueue(r2, now_utc=t0) == "enqueued"
        with pytest.raises(BufferOverflowError):
            buf.enqueue(r3, now_utc=t0)
        assert buf.counts() == (2, 0)

    # Re-open from disk to prove crash-safe persistence + drop_oldest eviction
    with EdgeTelemetryBuffer(db_file, max_buffered_records=2, overflow_policy="drop_oldest") as buf2:
        assert buf2.counts() == (2, 0)
        assert buf2.enqueue(r3, now_utc=t0) == "dropped_oldest_and_enqueued"
        due = buf2.peek_due(10, now_utc=t0 + timedelta(minutes=1))
        assert [rec.occurred_at for _, rec in due] == [r2.occurred_at, r3.occurred_at]


def test_gateway_forwarder_disconnect_backoff_reconnect_replay_and_dead_letter(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "forwarder.sqlite"
    t0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    site_id = uuid.uuid4()

    valid_1 = TelemetryRecordInput(
        "L01",
        "speed_reading",
        t0,
        "opc_ua_gateway",
        "good",
        Decimal(410),
        "rpm",
        gateway_id="gw-1",
    )
    bad_rec = TelemetryRecordInput(
        "L99",
        "heartbeat",
        t0 + timedelta(seconds=5),
        "mqtt_gateway",
        "good",
        gateway_id="gw-1",
    )
    valid_2 = TelemetryRecordInput(
        "L02",
        "heartbeat",
        t0 + timedelta(seconds=10),
        "mqtt_gateway",
        "good",
        gateway_id="gw-1",
    )

    with EdgeTelemetryBuffer(db_file) as buf:
        buf.enqueue(valid_1, now_utc=t0)
        buf.enqueue(bad_rec, now_utc=t0)
        buf.enqueue(valid_2, now_utc=t0)

        online = False
        received_batches: list[list[str]] = []

        def transport(records: Sequence[TelemetryRecordInput]) -> TelemetryBatchResult:
            if not online:
                raise TransientTransportError("DMZ link offline")
            received_batches.append([r.machine_code for r in records])
            rejected = [
                RejectedTelemetryItem(
                    index=idx,
                    machine_code=r.machine_code,
                    reasons=("Unknown or inactive machine_code 'L99'.",),
                )
                for idx, r in enumerate(records)
                if r.machine_code == "L99"
            ]
            # Simulate valid_2 already seen earlier on server (duplicate_count=1)
            dup_count = sum(1 for r in records if r.machine_code == "L02")
            accepted = len(records) - len(rejected) - dup_count
            return TelemetryBatchResult(
                site_id=site_id,
                received_count=len(records),
                accepted_count=accepted,
                duplicate_count=dup_count,
                rejected_count=len(rejected),
                rejected=tuple(rejected),
            )

        fwd = GatewayForwarder(
            buf,
            transport,
            batch_size=2,
            base_backoff_seconds=5.0,
            max_backoff_seconds=60.0,
        )

        # Fail #1 -> backoff 5s
        c1 = fwd.flush_once(now_utc=t0)
        assert not c1.connected
        assert c1.deferred == 2
        assert c1.backoff_seconds == 5.0
        assert fwd.health().connection_state == "disconnected"

        # Before backoff expires -> nothing attempted
        c_wait = fwd.flush_once(now_utc=t0 + timedelta(seconds=3))
        assert c_wait.attempted == 0

        # Fail #2 -> backoff doubles to 10s
        c2 = fwd.flush_once(now_utc=t0 + timedelta(seconds=6))
        assert not c2.connected
        assert c2.backoff_seconds == 10.0
        assert fwd.health().consecutive_failures == 2

        # Link restored after 10s -> flush_all drains both batches, parks L99 in dead-letter
        online = True
        cycles = fwd.flush_all(now_utc=t0 + timedelta(seconds=17))
        assert len(cycles) == 2
        assert received_batches == [["L01", "L99"], ["L02"]]

        snap = fwd.health()
        assert snap.connection_state == "degraded"  # dead-letter present
        assert snap.buffered_count == 0
        assert snap.dead_letter_count == 1
        assert snap.total_sent == 1
        assert snap.total_duplicates == 1
        assert snap.total_dead_lettered == 1
        assert snap.consecutive_failures == 0

        dead_letters = buf.list_dead_letters()
        assert len(dead_letters) == 1
        assert dead_letters[0].machine_code == "L99"
