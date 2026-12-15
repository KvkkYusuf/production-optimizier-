---
trigger: model_decision
description: Apply when implementing CSV/XLSX, ERP, MES, OPC UA, MQTT, PLC, SCADA, or other OT/IT integrations.
---
# Industrial Integration Rules
- MVP imports and industrial telemetry are inbound/read-only. Never implement PLC writes or machine control.
- Put OT connectivity behind a site gateway/DMZ; use outbound-only or tightly allowlisted connections where possible. No direct public internet exposure of PLCs.
- Validate source identity, timestamp, unit, quality/status, sequence, and duplicate handling for each telemetry point.
- Preserve raw event provenance and normalized values separately where needed. Handle late, duplicate, out-of-order, and missing messages.
- Use least-privilege credentials, certificate validation, rotation, network allowlists, and encrypted transport.
- Integration failure must not corrupt the planning database or block core UI/API. Use bounded queues, dead-letter handling, and health status.
