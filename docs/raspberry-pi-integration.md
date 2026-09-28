# Raspberry Pi Integration Contract

This document defines how Raspberry Pi should integrate with the backend for the Smart Grab-and-Go Vending Cabinet System.

## Role of Raspberry Pi

Raspberry Pi acts as the gateway / edge device. It may:

- poll the backend for a static-QR unlock request and recover the current session
- run local Edge Impulse object detection and sensor fusion
- persist confirmed and unresolved interaction evidence in the local event ledger
- send cabinet events and confirmed `product_interaction` events through the durable HTTP queue
- send the final cart derived from confirmed interactions

Raspberry Pi must not:

- decide payment outcome
- update wallet balances directly
- complete orders directly

The backend is the source of truth for session, persisted cart, order, wallet, and payment state. The Pi ledger is the durable source for edge evidence and replay.

## Required Backend Endpoints

### 0. Cabinet setup and device credential rotation

These endpoints are typically used by an admin or backend operator before Raspberry Pi starts calling session/event APIs.

Create cabinet:

`POST /api/v1/cabinets`

Rotate device credentials:

`POST /api/v1/cabinets/{cabinet_id}/rotate-device-credentials`

Create cabinet request:

```json
{
  "cabinet_code": "CAB-001",
  "name": "Cabinet 001"
}
```

Rotate device credentials response:

```json
{
  "cabinet_id": "33333333-3333-3333-3333-333333333333",
  "cabinet_code": "CAB-001",
  "device_code": "PI-CAB-001",
  "device_api_key": "plain-text-key-returned-once"
}
```

Store the rotated `device_api_key` securely on the Raspberry Pi side.

### 1. Acquire or recover a session

The normal cabinet flow uses a static QR code. The Pi polls:

- `GET /api/v1/device/pending-unlock`
- `GET /api/v1/device/current-session` during startup recovery

`POST /api/v1/sessions/from-qr` remains available for the dynamic-token compatibility flow described below.

### 2. Create session from a dynamic QR token

`POST /api/v1/sessions/from-qr`

Use this after QR code scanning/validation on the cabinet side.

Request:

```json
{
  "token": "base64ish-token-value",
  "cabinet_code": "CAB-001"
}
```

Successful response:

```json
{
  "id": "44444444-4444-4444-4444-444444444444",
  "session_code": "SES-ABC123DEF456",
  "user_id": "11111111-1111-1111-1111-111111111111",
  "cabinet_id": "33333333-3333-3333-3333-333333333333",
  "cabinet_code": "CAB-001",
  "qr_token_id": "22222222-2222-2222-2222-222222222222",
  "total_amount": "0.00",
  "status": "authorized",
  "opened_at": null,
  "closed_at": null,
  "completed_at": null,
  "cancel_reason": null,
  "created_at": "2026-03-22T09:56:00Z",
  "updated_at": "2026-03-22T09:56:00Z"
}
```

### 3. Send device events

`POST /api/v1/device-events`

Supported event types:

- `unlock_sent`
- `unlock_failed`
- `door_opened`
- `door_closed`
- `product_interaction`
- `cart_ready`
- `device_online`
- `device_offline`

Request:

```json
{
  "cabinet_id": "33333333-3333-3333-3333-333333333333",
  "session_id": "44444444-4444-4444-4444-444444444444",
  "device_type": "raspberry_pi",
  "device_code": "PI-CAB-001",
  "event_type": "door_opened",
  "correlation_id": "evt-20260322-0001",
  "payload_json": {
    "sensor": "reed_switch",
    "timestamp": "2026-03-22T09:56:12Z"
  }
}
```

For `product_interaction`, `correlation_id` is the fusion `event_id`, and retries must reuse it:

```json
{
  "cabinet_id": "33333333-3333-3333-3333-333333333333",
  "session_id": "44444444-4444-4444-4444-444444444444",
  "device_type": "raspberry_pi",
  "device_code": "PI-CAB-001",
  "event_type": "product_interaction",
  "correlation_id": "fusion-01JXYZ",
  "payload_json": {
    "event_id": "fusion-01JXYZ",
    "status": "CONFIRMED",
    "action": "PICKUP",
    "sku_id": "milo_180ml",
    "track_id": 27,
    "source_shelf": "shelf_2",
    "destination_shelf": null,
    "expected_shelf": "shelf_2",
    "placement_status": "CORRECT",
    "vision_confidence": 0.94,
    "weight_delta_g": -191.4,
    "expected_weight_g": 190.0,
    "weight_match_score": 0.96,
    "timestamp_monotonic": 123.4,
    "evidence": {}
  }
}
```

Only `CONFIRMED` interactions update the backend session cart. `UNRESOLVED` interactions remain in the Pi event ledger, block finalization, and are not posted as cart mutations.

### 4. Finalize cart for a session

`POST /api/v1/sessions/{session_id}/finalize-cart`

Use this only after:

- the door has been closed
- `cart_ready` has been sent successfully

Request:

```json
{
  "source": "pi_camera",
  "confidence": 0.97,
  "items": [
    {
      "product_id": null,
      "sku": "milo_180ml",
      "name": "Milo 180ml",
      "unit_price": "12000.00",
      "quantity": 2
    }
  ],
  "note": "Final cart from Raspberry Pi"
}
```

Successful response:

```json
{
  "message": "Cart finalized successfully.",
  "session": {
    "id": "44444444-4444-4444-4444-444444444444",
    "status": "pending_checkout"
  },
  "order": {
    "id": "55555555-5555-5555-5555-555555555555",
    "order_code": "ORD-XYZ123456789",
    "payment_status": "unpaid",
    "status": "confirmed",
    "final_amount": "24000.00"
  }
}
```

## Event Ordering Rules

Expected order:

1. `unlock_sent`
2. `door_opened`
3. zero or more confirmed `product_interaction` events while the session is `shopping`
4. `door_closed`
5. any late confirmed `product_interaction` reconciliation while the session is `pending_checkout`
6. `cart_ready`

Notes:

- `door_opened` accepts `authorized`/`unlocked` and is idempotently accepted after
  `unlock_sent` has already moved the session to `shopping`.
- `door_closed` accepts `shopping` or `unlocked` and moves the session to
  `pending_checkout`.
- `product_interaction` is accepted only in `shopping` or `pending_checkout`.
- `cart_ready` does not complete the session and does not trigger payment by itself.
- The Pi must not send `cart_ready` while unresolved fusion evidence remains.

## Required Fields

### `cabinet_id`

- Backend UUID of the cabinet
- Must match a real cabinet in the backend

### `session_id`

- Required for session-bound events
- May be omitted for `device_online` and `device_offline`

### `event_type`

- Must be one of the supported backend values

### `correlation_id`

- Required for reliable idempotency
- Must identify the logical event and remain unchanged across retries

### `device_type`

Recommended fixed value:

```text
raspberry_pi
```

### `device_code`

Stable device identifier, for example:

```text
PI-CAB-001
```

## Authentication Recommendation

For a graduation project, the most practical option is per-device API key authentication.

Required cabinet-bound device headers:

```text
X-Device-Code: PI-CAB-001
X-Device-Key: <cabinet-specific-secret>
```

Recommended setup flow:

1. create cabinet in backend
2. rotate device credentials
3. configure `X-Device-Code` and `X-Device-Key` on Raspberry Pi
4. use those headers on all Pi-facing session/event/finalize-cart calls

Use one API key per Raspberry Pi and bind it to exactly one cabinet. The
backend stores only the key hash and returns the plain key once when an admin
rotates credentials. `ALLOW_LEGACY_SHARED_DEVICE_KEY` defaults to `false`, so
the old global shared key is rejected in normal runs.

## Retry and Idempotency Rules

### Session creation from QR

- Retry only on timeout or `5xx`
- Do not blindly retry `4xx`

### Device events

- Always send a stable `correlation_id` and `Idempotency-Key`
- Retry on network failure or `5xx`
- Do not retry `409` until the current session state is checked
- For `product_interaction`, reuse the fusion `event_id` for both identifiers

### Finalize cart

- Retry only on timeout or `5xx`
- Use the same `session_id`
- The backend already blocks duplicate order creation for the same session

Current backend support:

- `correlation_id` can be used as an idempotency key for device events
- `Idempotency-Key` is supported on `POST /api/v1/sessions/{session_id}/finalize-cart`
- repeated `POST /api/v1/sessions/from-qr` with the same used token returns the existing session when safe

## Durable delivery and restart recovery

The Pi writes outbound requests to its SQLite durable queue before delivery. With `BACKGROUND_SYNC_ENABLED=true`, `BackendEventSync` drains that queue; retryable failures remain queued. The event ledger separately records fusion results and whether a confirmed result has been handed to the durable queue.

On restart, the gateway recovers any `shopping`, `unlocked`, or `pending_checkout` session from `GET /api/v1/device/current-session`, rebuilds the temporary cart by replaying confirmed ledger events, and re-enqueues confirmed events that were not yet handed off. Backend uniqueness on `(cabinet_id, correlation_id)` makes replay safe.

## Failure Cases Raspberry Pi Should Handle

- QR token expired
- QR token already used
- cabinet not found
- session not found
- invalid event ordering
- cart not ready for finalization
- duplicate final cart submission

Recommended behavior:

- log request + response with `correlation_id`
- surface clear operator-facing error states on the Pi side
- avoid local business decisions about payment or order completion

## End-to-End Example

1. Flutter scans the cabinet static QR and calls `POST /api/v1/sessions/request-unlock`.
2. Pi receives the authorized session from `GET /api/v1/device/pending-unlock`.
3. Pi unlocks the cabinet and queues `unlock_sent`; `door_opened` may follow.
4. Camera tracking and per-shelf weight events feed sensor fusion.
5. Each confirmed pickup/return is committed to the edge ledger, reduced into the
   temporary cart, and queued as `product_interaction`.
6. Backend idempotently updates `SessionCart` and Flutter receives `cart.updated`.
7. Pi receives `door_closed`, waits for fusion evidence to settle, and refuses
   automatic checkout if unresolved evidence remains.
8. Pi queues `cart_ready` and the final cart.
9. Backend normalizes the cart against inventory, creates the order, and runs its
   payment flow.
10. Session becomes `completed` only if payment succeeds.
