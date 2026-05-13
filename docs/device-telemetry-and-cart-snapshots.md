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

`device_telemetry_raw` stores append-only sensor and hardware telemetry:

- weight readings
- hardware status
- door/lock/relay state payloads
- raw device payloads
- device timestamp and backend receive timestamp

In the current model, the cabinet UUID is used as the device identifier because there is no separate device table yet.

## Cart Snapshots vs Orders

`session_cart_snapshots` stores inferred or submitted cart snapshots for audit and replay. These are not the final business record.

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

## Current Limitations

- Redis is not used. It can be added later as a live cache or stream layer.
- Raspberry Pi local durable queue is not implemented yet.
- There is no camera/AI evidence model yet.
- `device_telemetry_raw` uses cabinet UUID as device id until a separate device model exists.
- Temp-cart snapshots do not currently include confidence; final-cart snapshots store request confidence when provided.

## Future Plan

- Add Raspberry Pi local durable queue for offline telemetry buffering.
- Add Redis as optional live cache/stream layer, with the database remaining the audit source.
- Add camera/AI evidence records linked to sessions, cart snapshots, and orders.
