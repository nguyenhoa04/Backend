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

Session creation from QR and cabinet lookup remain synchronous because the Pi needs their response before it can unlock a cabinet or associate events with the backend cabinet/session.

## Replay Behavior

The gateway attempts to send a queued item immediately after enqueue. If the request fails or times out, the item remains `pending` with `last_error` and `next_attempt_at`. `SessionController.bootstrap()` and `SessionController.poll_once()` call `sync_pending_queue()` so pending items are replayed after restart and during normal operation.

Successful backend responses mark the item `sent` and store response status/body for audit. Failed items remain retryable unless `PI_QUEUE_MAX_ATTEMPTS` is configured and exhausted.

## Idempotency

Each queued write carries an `Idempotency-Key` header. Final cart submission uses the existing `finalize-{session_id}` key and deduplicates pending/sent queue records by that key, preventing repeated local rows when the Pi loses the backend response and retries.

Telemetry and device event writes get generated keys derived from the item type and correlation ID. Backend idempotency remains the final guard against duplicate effects on protected endpoints.

## Correlation IDs

Each queued item carries an `X-Correlation-ID` header. Device events also include the correlation ID in the persisted backend payload. This lets logs and database audit records connect UART/session activity with backend writes and acknowledgements.

## Current Limitations

- The backend does not yet persist `X-Correlation-ID` headers for every telemetry/order/payment/wallet record.
- The Pi queue is a local SQLite outbox, not a distributed broker.
- Camera/AI evidence, Redis live streams, and Raspberry Pi local hardware event compaction are future layers.
