# Raspberry Pi Integration Contract

This document defines how Raspberry Pi should integrate with the backend for the Smart Grab-and-Go Vending Cabinet System.

## Role of Raspberry Pi

Raspberry Pi acts as the gateway / edge device. It may:

- send QR validation requests
- send cabinet and device events
- send final cart data after a shopping session

Raspberry Pi must not:

- decide payment outcome
- update wallet balances directly
- complete orders directly

The backend is the source of truth for session state, order state, wallet state, and payment result.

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

### 1. Create session from QR token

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

### 2. Send device events

`POST /api/v1/device-events`

Supported event types:

- `unlock_sent`
- `unlock_failed`
- `door_opened`
- `door_closed`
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

### 3. Finalize cart for a session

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
      "sku": "SKU-100",
      "name": "Orange Juice",
      "unit_price": "25000.00",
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
    "final_amount": "50000.00"
  }
}
```

## Event Ordering Rules

Expected order:

1. `unlock_sent`
2. `door_opened`
3. `door_closed`
4. `cart_ready`

Notes:

- `door_opened` is rejected if the session is not in an authorized/unlocked state.
- `door_closed` is rejected if the session never reached shopping state.
- `cart_ready` does not complete the session and does not trigger payment by itself.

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

- Strongly recommended for traceability
- Should be unique per event attempt from Raspberry Pi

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

Recommended header:

```text
X-Device-Key: <secret>
```

Current demo configuration:

- header name: `X-Device-Key`
- environment variable: `PI_SHARED_API_KEY`

Preferred cabinet-bound device headers:

```text
X-Device-Code: PI-CAB-001
X-Device-Key: <cabinet-specific-secret>
```

Recommended setup flow:

1. create cabinet in backend
2. rotate device credentials
3. configure `X-Device-Code` and `X-Device-Key` on Raspberry Pi
4. use those headers on all Pi-facing session/event/finalize-cart calls

Recommended approach:

- one API key per Raspberry Pi
- map device key to cabinet/device identity
- store only hashed device keys in the backend later

Simpler demo alternative:

- shared bearer token for all demo Raspberry Pi devices

Example:

```text
Authorization: Bearer demo-pi-token
```

## Retry and Idempotency Rules

### Session creation from QR

- Retry only on timeout or `5xx`
- Do not blindly retry `4xx`

### Device events

- Always send `correlation_id`
- Retry on network failure or `5xx`
- Do not retry `409` until the current session state is checked

### Finalize cart

- Retry only on timeout or `5xx`
- Use the same `session_id`
- The backend already blocks duplicate order creation for the same session

Current backend support:

- `correlation_id` can be used as an idempotency key for device events
- `Idempotency-Key` is supported on `POST /api/v1/sessions/{session_id}/finalize-cart`
- repeated `POST /api/v1/sessions/from-qr` with the same used token returns the existing session when safe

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

1. Pi receives QR token and cabinet code
2. Pi calls `POST /api/v1/sessions/from-qr`
3. Pi sends `unlock_sent`
4. Pi sends `door_opened`
5. Pi sends `door_closed`
6. Pi sends `cart_ready`
7. Pi sends final cart
8. Backend creates order
9. Backend payment is triggered by backend-side flow
10. Session becomes `completed` only if payment succeeds
