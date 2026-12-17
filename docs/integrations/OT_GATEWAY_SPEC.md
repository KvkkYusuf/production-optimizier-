# Read-Only OT Gateway, MQTT/OPC UA & ERP/MES Integration Specification

This specification defines the Phase 8 read-only OT telemetry and ERP/MES reconciliation architecture. It enforces `.agents/rules/09-industrial-integrations.md`: **no PLC writes or machine-control commands are permitted in this product scope**.

## 1. Factory PLC/SCADA Discovery Template (S5.1 / S5.2 Pilot Checklist)

Complete this inventory table with the factory OT/IT team before connecting any edge gateway:

| Field | Required Detail |
|---|---|
| `site_code` | Site identifier matching the tenant site configuration |
| `machine_code` | Active `machines.code` in the planner database (e.g., `L01`, `FIN01`) |
| `plc_vendor_model` | PLC/SCADA vendor, CPU model, firmware (e.g., Siemens S7-1500, Rockwell CompactLogix) |
| `protocol` | `OPC UA` (preferred native) or `MQTT` (via read-only broker) |
| `endpoint_or_node` | OPC UA read-only node ID (`ns=...;s=...`) or Modbus/PLC tag mapped by gateway |
| `signal_type` | One of the supported `event_type` values in Section 4 |
| `unit` | Explicit engineering unit (`rpm`, `m2/h`, `m/min`, `pcs`, `kWh`, `min`) |
| `sampling_interval_s` | Polling/publish cadence (typical: 15–60s; heartbeat <= 300s) |
| `ot_owner` | Named factory OT/maintenance contact |

## 2. OT/IT Network Segmentation & DMZ Architecture

```text
[PLC / SCADA Zone]  -- (Read-Only OPC UA / Local Broker) -->  [DMZ Edge Gateway]  -- (Outbound HTTPS + TLS) -->  [Planner API]
  No internet access                                          SQLite Store-and-Forward                          POST /api/v1/integrations/sites/{site_id}/telemetry/batch
  No inbound ports from IT/Cloud                              Read-only credentials / certs                     Tenant + Site RBAC + Audit Log
```

Security invariants:
1. **No direct public internet exposure**: PLCs remain inside the isolated OT VLAN; only the DMZ edge gateway initiates outbound TLS connections to the planner API.
2. **Read-only credentials & guards**:
   - OPC UA accounts must be bound to read-only node views (`AccessLevel = CurrentRead`). `normalize_opc_ua_reading` rejects `operation != "read"` or `"write"` in `access_level` with `ReadOnlyViolationError`.
   - MQTT broker ACLs on the edge gateway grant `subscribe`-only permissions on `ot/v1/{site_code}/+/+`. `parse_mqtt_telemetry_message` rejects command/write topics (`cmd`, `command`, `write`, `set`, `control`, `actuate`, `plc_write`) and write payload keys (`command`, `write`, `setpoint`, `plc_command`) with `ReadOnlyViolationError`.
3. **Secret hygiene**: `validate_telemetry_record` and protocol adapters reject payloads containing credential/secret-like keys (`password`, `secret`, `token`, `api_key`, `authorization`, `credential`) and cap `raw_payload` at `8192` UTF-8 bytes.

## 3. Protocol Selection

- **Shop-floor to Edge Gateway**:
  - **OPC UA** (`source_type="opc_ua_gateway"`): Preferred when modern PLCs/SCADA expose an OPC UA server with `SourceTimestamp` and `StatusCode` (`Good`, `Uncertain*`, `Bad*`).
  - **MQTT** (`source_type="mqtt_gateway"`): Used when an industrial gateway or broker fans out normalized JSON telemetry over `ot/v1/...`.
- **Edge Gateway to Planner Backend**:
  - Buffered **HTTPS `POST`** batches (`1..500` records per request) to `/api/v1/integrations/sites/{site_id}/telemetry/batch`.

## 4. MQTT Topic & Payload Standard

- **Topic template**: `ot/v1/{site_code}/{machine_code}/{event_type}`
- **Allowed `event_type` values**:
  - `heartbeat` (liveness ping)
  - `status_change` (running / idle / fault state)
  - `speed_reading` (**requires `value` + `unit`**)
  - `counter_tick` (**requires `value` + `unit`**)
  - `energy_kwh` (**requires `value` + `unit`**)
  - `downtime_signal` (stop/fault duration or trigger)
- **Allowed `quality_code` values**: `good`, `uncertain`, `bad`, `stale`
- **Mandatory JSON fields**: `occurred_at` (ISO-8601 with explicit timezone offset, stored in UTC), `quality_code`, `gateway_id` (`1..80` chars).
- **Optional JSON fields**: `value` (finite decimal), `unit` (`1..30` chars, mandatory whenever `value` is present or for measurement `event_type`s), `sequence_no` (non-negative integer), `tag_id`.

Example MQTT payload on `ot/v1/SITE_A/L01/speed_reading`:

```json
{
  "occurred_at": "2026-12-16T10:15:30+03:00",
  "quality_code": "good",
  "gateway_id": "gw-loom-01",
  "value": "420.5",
  "unit": "rpm",
  "sequence_no": 42,
  "tag_id": "DB10.DBD4"
}
```

## 5. Store-and-Forward Buffering, Replay Deduplication & Dead-Letter Handling

Implemented in `backend/src/carpet_planner/integrations/ot_gateway.py`:
- **Crash-safe local queue (`EdgeTelemetryBuffer`)**: SQLite (`journal_mode=WAL`, `synchronous=FULL`) persists buffered events across gateway restarts with bounded capacity (`max_buffered_records`) and explicit overflow policy (`reject_new` or `drop_oldest`).
- **Disconnect & exponential backoff (`GatewayForwarder`)**: Transient network/HTTP failures (`ConnectionError`, `TimeoutError`, `TransientTransportError`) defer due batches with exponential backoff (`base * 2^(failures - 1)` capped at `max_backoff_seconds`) and prevent retry storms until cooldown expires.
- **Replay deduplication**: Both `EdgeTelemetryBuffer` and `ingest_telemetry_batch` deduplicate on `(machine_id/code, event_type, occurred_at_utc, source_type)`, so replaying acknowledged batches after lost ACKs creates zero duplicate `machine_events` rows.
- **Dead-letter isolation**: Server-side per-record rejections (unknown machine, missing unit, future clock skew `> 5` min, secret-bearing `raw_payload`) are moved out of the retry queue into `dead_letter_events` so one malformed record never blocks valid telemetry.
- **Out-of-order freshness**: `get_site_telemetry_freshness` ranks `machine_events` by `(occurred_at DESC, id DESC)`, so late-arriving historical readings do not overwrite fresher machine status.

## 6. Read-Only ERP/MES Order & Inventory Reconciliation

- Endpoints:
  - `POST /api/v1/integrations/sites/{site_id}/reconcile/orders` (`orders:read`)
  - `POST /api/v1/integrations/sites/{site_id}/reconcile/inventory` (`inventory:read`)
  - `GET /api/v1/integrations/sites/{site_id}/health` (`machines:read`)
- Reconciliation aggregates order lines per `(order_no, product_code)` and material balances per `material_code`, compares quantities, due-date tolerances, and statuses, records an audit event (`erp_reconcile_orders` / `erp_reconcile_inventory`), and **never mutates planning orders or inventory balances**.
