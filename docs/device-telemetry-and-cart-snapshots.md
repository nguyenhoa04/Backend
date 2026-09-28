# Device Telemetry And Cart Snapshots

The database is the durable audit source for device telemetry and cart inference records. The existing in-memory stores remain useful for demo/live "latest value" screens, but they are not the audit source of truth.

## Device Events vs Raw Telemetry

`device_events` stores discrete lifecycle events that drive session state:

- `unlock_sent`
- `unlock_failed`
- `door_opened`
- `door_closed`
- `cart_ready`
- `device_online`
- `device_offline`
- `product_interaction` (confirmed pickup/return with fused evidence)

`device_telemetry_raw` stores append-only sensor and hardware telemetry:

- weight readings
- hardware status
- door/lock/relay state payloads
- raw device payloads
- device timestamp and backend receive timestamp

In the current model, the cabinet UUID is used as the device identifier because there is no separate device table yet.

Raw weight telemetry is diagnostic input. It does not identify a SKU and does
not directly mutate commerce state. The Pi stores confirmed and unresolved
fusion evidence in its local `EventLedger`; only confirmed results are sent to
the backend as `product_interaction`.

## Cart Snapshots vs Orders

`session_cart_snapshots` stores inferred or submitted cart snapshots for audit. The
persistent `session_carts` tables, rather than snapshots, hold the current backend cart
across restarts. Snapshots are not the final business record.

Orders and order items remain the business record used for payment and wallet charging. Cart snapshots explain what the Pi/backend believed before or during finalization.

## Write Endpoints

These endpoints persist audit rows and also update the existing in-memory latest-cache:

- `POST /api/v1/device-telemetry/hardware-status`
- `POST /api/v1/device-telemetry/weight`
- `POST /api/v1/device-telemetry/temp-cart`

`POST /api/v1/sessions/{session_id}/finalize-cart` persists a final cart snapshot before creating the order. The current assumption is that finalize-cart submissions are Pi-originated unless the request includes a `source`.

## Read Endpoints

Raw telemetry audit reads:

- `GET /api/v1/device-telemetry/sessions/{session_id}/raw`
- `GET /api/v1/device-telemetry/devices/{device_id}/raw`

Cart snapshot audit reads:

- `GET /api/v1/sessions/{session_id}/cart-snapshots`

These debug/audit reads require admin or operator JWT access.

## Idempotency

`finalize-cart` is protected by `Idempotency-Key`. A retry with the same key returns the stored response before service logic runs, so it does not create duplicate final cart snapshots.

Device telemetry endpoints are append-only telemetry ingestion endpoints and are not idempotent in this phase. If the Pi needs exactly-once telemetry ingestion later, add a device-side event id or correlation key.

`POST /api/v1/device-events` is idempotent at both request and business-event
levels. Product interactions use the fusion event ID as correlation identity,
and the database enforces unique `(cabinet_id, correlation_id)`.

## Current Limitations

- Redis is optional and disabled by default; when enabled it stores latest live values only.
- Pi HTTP delivery uses a local durable SQLite outbox and background replay.
- Full fusion evidence is stored in the Pi SQLite event ledger. Confirmed evidence is
  also embedded in `device_events.payload_json`, but there is no normalized backend
  evidence table or backend record for unresolved evidence.
- `device_telemetry_raw` uses cabinet UUID as device id until a separate device model exists.
- Temp-cart snapshots do not currently include confidence; final-cart snapshots store request confidence when provided.

## Future Plan

- Add a backend evidence model only if server-side review/search of full vision and weight evidence is required.
- Add an explicit operator resolution workflow for unresolved interactions.
