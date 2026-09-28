# Raspberry Pi Durable Queue and Correlation IDs

The Raspberry Pi gateway now writes backend-bound audit events to a local SQLite outbox before sending them over HTTP. This keeps hardware/session telemetry retryable across backend timeouts, network loss, and process restarts.

## Queue Storage

The local database path is configured with `PI_QUEUE_DB_PATH` and defaults to `pi_gateway_queue.db`.

The `outbox_queue` table stores:

- `event_id`, `correlation_id`, `idempotency_key`
- optional `sequence_no`, `session_id`, `device_id`, `cabinet_id`
- request metadata: `item_type`, `endpoint`, `method`, `headers_json`, `payload_json`
- delivery state: `status`, `attempt_count`, `last_error`, `next_attempt_at`, `sent_at`
- acknowledgement data: `ack_status_code`, `ack_response_json`

## Queued Writes

These Pi-to-backend writes are queued before HTTP send:

- `POST /device-events`
- `POST /device-telemetry/hardware-status`
- `POST /device-telemetry/weight`
- `POST /device-telemetry/temp-cart`
- `POST /sessions/{session_id}/finalize-cart`

Confirmed sensor-fusion results use `device_event:product_interaction`; unresolved
results stay in the separate fusion event ledger and are not sent to the backend.

Session creation from QR and cabinet lookup remain synchronous because the Pi needs their response before it can unlock a cabinet or associate events with the backend cabinet/session.

## Replay Behavior

With the default `BACKGROUND_SYNC_ENABLED=true`, enqueue returns immediately and
`BackendEventSync` drains the queue on a background thread. If background sync is
disabled, enqueue attempts immediate delivery and `SessionController.bootstrap()` /
`poll_once()` replay pending items. Failed requests remain `pending` with
`last_error` and `next_attempt_at`.

Successful backend responses mark the item `sent` and store response status/body for audit. Failed items remain retryable unless `PI_QUEUE_MAX_ATTEMPTS` is configured and exhausted.

## Idempotency

Each queued write carries an `Idempotency-Key` header. Final cart submission uses the existing `finalize-{session_id}` key and deduplicates pending/sent queue records by that key, preventing repeated local rows when the Pi loses the backend response and retries.

Telemetry and lifecycle-event writes get generated keys derived from the item type and
correlation ID. A product interaction uses its deterministic fusion event ID for the
queue event/correlation identity and `product-event:<event_id>` for request
idempotency. Backend idempotency plus the unique cabinet/correlation index remain the
final guards against duplicate cart effects.

## Correlation IDs

Each queued item carries an `X-Correlation-ID` header. Device events also include the correlation ID in the persisted backend payload. This lets logs and database audit records connect UART/session activity with backend writes and acknowledgements.

## Current Limitations

- The backend does not yet persist `X-Correlation-ID` headers for every telemetry/order/payment/wallet record.
- The Pi queue is a local SQLite outbox, not a distributed broker.
- Full camera/weight fusion evidence is durable in the separate Pi `EventLedger`;
  it is not copied into every outbox row or a dedicated backend evidence table.
