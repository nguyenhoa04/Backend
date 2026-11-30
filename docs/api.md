# API reference

Base path: `/api/v1`. Health checks live outside that prefix.

```mermaid
flowchart LR
  subgraph publicAPI [No device header]
    users[Users]
    wallets[Wallets]
    qr[QR access]
    orders[Orders]
    payments[Payments]
  end
  subgraph deviceAPI [Device credentials]
    sessions[Sessions]
    events[Device events]
  end
  subgraph adminAPI [X-User-Id admin]
    inventory[Admin cabinets]
  end
```

OpenAPI with request and response schemas is at `/docs`.

## Errors

Failures use one envelope:

```json
{
  "success": false,
  "detail": "Human-readable message.",
  "error": {
    "code": "http_409",
    "message": "Human-readable message.",
    "details": null
  }
}
```

| Status | When |
| --- | --- |
| 400 | Business rule failed, such as an empty cart or an insufficient wallet |
| 401 | Missing or wrong device key, or login failed |
| 403 | `X-User-Id` is not an admin |
| 404 | Row does not exist |
| 409 | State conflict, such as a duplicate order or an illegal session transition |
| 422 | Request body failed validation |
| 502 | payOS returned an error |
| 503 | payOS credentials or return URLs are missing |

## Health

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/` | Service name and docs link |
| GET | `/health` | Liveness |

## Users

Login checks the password and returns the user. It does not issue a JWT.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/users` | Create a customer. 201 |
| GET | `/users` | List users. Query `offset`, `limit` |
| GET | `/users/{user_id}` | Fetch one user |
| POST | `/users/login` | Body `email`, `password` |

## Wallets

A user has one wallet. Top-up writes a `topup` ledger row and increases `balance`.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/wallets/users/{user_id}` | Create the wallet. 201 |
| GET | `/wallets/users/{user_id}` | Fetch the wallet |
| POST | `/wallets/users/{user_id}/topup` | Body `amount`, `description` |
| GET | `/wallets/{wallet_id}/transactions` | Ledger page |

## Cabinets

Creating a cabinet does not return a device key. Rotation returns `device_api_key` once. Only the hash is stored.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/cabinets` | Body `cabinet_code`, `name`. 201 |
| GET | `/cabinets` | List cabinets |
| GET | `/cabinets/{cabinet_id}` | Fetch one cabinet |
| POST | `/cabinets/{cabinet_id}/rotate-device-credentials` | Issue a new device code and key |

## Admin inventory

Requires `X-User-Id` of a user whose role is `admin`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/admin/cabinets/{cabinet_id}/inventory` | Current SKUs and quantities |
| POST | `/admin/cabinets/{cabinet_id}/refill` | Add stock and write a refill log |
| GET | `/admin/cabinets/{cabinet_id}/refill-logs` | Refill history |

Refill returns 409 while the cabinet has an active shopping session.

## QR access

Tokens expire after `QR_TOKEN_TTL_MINUTES` and can open one session.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/qr-access/generate` | Body `user_id`, `cabinet_code`. 201 |
| POST | `/qr-access/validate` | Check a token without creating a session |
| GET | `/qr-access/{token}` | Debug lookup |

## Registration QR

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/registration-qr/validate` | Body `token`. Returns cabinet context for onboarding |

## Shopping sessions

`POST /sessions/from-qr` and `POST /sessions/{session_id}/finalize-cart` require device credentials.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/sessions/from-qr` | Body `token`, `cabinet_code`. Creates an `authorized` session. 201 |
| GET | `/sessions` | List sessions |
| GET | `/sessions/{session_id}` | Fetch one session |
| POST | `/sessions/{session_id}/finalize-cart` | Body `items[]` of `sku`, `name`, `unit_price`, `quantity`. Optional `Idempotency-Key`. 201 |

Finalize-cart requires status `pending_checkout` and a stored `cart_ready` event. It creates the order and does not charge the customer.

## Device events

`POST /device-events` requires device credentials. Session-bound events must follow the transition diagram in [Workflows](workflows.md).

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/device-events` | Body `event_type`, `device_type`, `device_code`, optional `session_id` and `payload`. 201 |
| GET | `/device-events` | List events |
| GET | `/device-events/sessions/{session_id}` | Events for one session |
| GET | `/device-events/cabinets/{cabinet_id}` | Events for one cabinet |

`event_type` is one of `unlock_sent`, `unlock_failed`, `door_opened`, `door_closed`, `cart_ready`, `device_online`, `device_offline`.

## Orders

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/orders/from-session` | Body `session_id`, `items[]`, optional `discount_amount`. 201 |
| GET | `/orders/{order_id}` | Fetch one order and its item snapshots |
| GET | `/orders` | List orders |
| GET | `/orders/by-session/{session_id}` | Order for a session |

Item fields on this route are `sku_snapshot`, `product_name_snapshot`, `unit_price`, and `quantity`. Prices are decimal strings. Currency is `DEFAULT_CURRENCY` (`VND`).

## Payments

Wallet routes accept an optional `Idempotency-Key`.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/payments/orders/{order_id}/pay` | Debit the wallet and complete the session |
| POST | `/payments/orders/{order_id}/refund` | Credit the wallet for a wallet-paid order |
| POST | `/payments/orders/{order_id}/payos` | Create or reuse a payOS payment link |
| GET | `/payments/orders/{order_id}/payos` | Refresh the link and settle it when payOS reports it paid |
| POST | `/payments/orders/{order_id}/payos/cancel` | Cancel an unpaid link |
| POST | `/payments/payos/webhook` | payOS payment notification. Signature required |
| POST | `/payments/payos/webhook/confirm` | Register the webhook URL with payOS |

payOS create body may include `description` (max 25 characters), `return_url`, and `cancel_url`. The response includes `checkout_url`, `qr_code`, `payos_order_code`, `amount`, and `status`.

The webhook must return a 2xx body after the checksum is checked. Settlement happens only when the signed payload has code `00` and the amount matches the stored link.

## Device credential examples

Cabinet-bound:

```http
X-Device-Code: PI-CAB-DEMO-001
X-Device-Key: <key returned by rotation>
```

Shared demo key:

```http
X-Device-Key: demo-pi-key
```

Admin:

```http
X-User-Id: <uuid of a user with role admin>
```
