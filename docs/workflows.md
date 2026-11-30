# Workflows

These diagrams match the service rules. A step that is not drawn here does not change session or payment state.

## Grab-and-go visit

```mermaid
sequenceDiagram
  actor Customer
  participant Phone
  participant API
  participant Pi as Raspberry Pi
  participant ESP as ESP32

  Customer->>Phone: Choose cabinet
  Phone->>API: POST /qr-access/generate
  API-->>Phone: Single-use token
  Customer->>Pi: Present QR
  Pi->>API: POST /sessions/from-qr
  API-->>Pi: Session authorized
  Pi->>ESP: Unlock
  Pi->>API: unlock_sent
  ESP-->>Pi: Door opened
  Pi->>API: door_opened
  Note over Customer,ESP: Customer takes items
  ESP-->>Pi: Door closed
  Pi->>API: door_closed
  Pi->>API: cart_ready
  Pi->>API: POST /sessions/{id}/finalize-cart
  API-->>Pi: Order unpaid, session pending_checkout
  Phone->>API: Pay with wallet or payOS
  API-->>Phone: Order paid, session completed
```

Finalize-cart creates the order and moves the session to `pending_checkout` if it is not already there. It does not take money. The session becomes `completed` only inside a successful wallet debit or a fulfilled payOS payment.

## QR access

```mermaid
stateDiagram-v2
  [*] --> valid: generate
  valid --> used: session created from the token
  valid --> expired: expires_at has passed
  valid --> revoked: token revoked
  used --> [*]
  expired --> [*]
  revoked --> [*]
```

`POST /qr-access/validate` checks the token and does not create a session. `POST /sessions/from-qr` checks it and consumes it. A second session for the same token is rejected. The token is bound to one cabinet code.

## Device events

```mermaid
flowchart TD
  event[Device event] --> known{Event type}
  known -->|unlock_sent| auth{status is authorized}
  auth -->|yes| unlocked[status = unlocked]
  auth -->|no| reject[409 conflict]
  known -->|unlock_failed| canFail{authorized or unlocked}
  canFail -->|yes| failed[status = failed]
  canFail -->|no| reject
  known -->|door_opened| canShop{authorized or unlocked}
  canShop -->|yes| shopping[status = shopping]
  canShop -->|no| reject
  known -->|door_closed| isShopping{status is shopping}
  isShopping -->|yes| checkout[status = pending_checkout]
  isShopping -->|no| reject
  known -->|cart_ready| isCheckout{status is pending_checkout}
  isCheckout -->|yes| recorded[event stored, status unchanged]
  isCheckout -->|no| reject
  known -->|device_online or device_offline| recorded
```

`device_online` and `device_offline` are stored and do not move the session. If the request includes `X-Device-Code`, the session must belong to that cabinet.

## Cart finalization

```mermaid
flowchart TD
  start[Finalize cart] --> ready{status is pending_checkout}
  ready -->|no| conflict[409]
  ready -->|yes| cart{cart_ready event exists}
  cart -->|no| conflict
  cart -->|yes| items{items not empty}
  items -->|no| bad[400]
  items -->|yes| order[Create confirmed unpaid order]
  order --> done[Return order and session]
```

One order is allowed per session. A repeated call with the same `Idempotency-Key` returns the existing order. A repeated call without that key, after an order exists, returns 409.

The order total is the sum of `unit_price * quantity`. Finalize-cart sends discount as zero. `POST /orders/from-session` can apply a discount that does not exceed the subtotal.

## Wallet payment

```mermaid
flowchart TD
  pay[POST /payments/orders/id/pay] --> open{Open payOS link?}
  open -->|yes| block[409 cancel the link first]
  open -->|no| state{Order unpaid and not cancelled}
  state -->|no| conflict[409]
  state -->|yes| funds{Wallet balance covers final_amount}
  funds -->|no| markFailed[payment_status = failed]
  markFailed --> insufficient[400 insufficient balance]
  funds -->|yes| debit[Append debit transaction and reduce balance]
  debit --> done[Order completed and paid, session completed]
```

The ledger row stores the balance before and after the debit. A refund of a wallet payment appends a credit and sets the order to `cancelled` and `refunded`. Orders settled by payOS cannot be refunded into the wallet, because that balance was never debited.

## payOS payment

```mermaid
sequenceDiagram
  participant Phone
  participant API
  participant PayOS as payOS or local sandbox

  Phone->>API: POST /payments/orders/{id}/payos
  API->>PayOS: POST /v2/payment-requests
  Note over API,PayOS: HMAC of amount, cancelUrl, description, orderCode, returnUrl
  PayOS-->>API: checkoutUrl, qrCode, signature
  API-->>Phone: Pending payment link
  Phone->>PayOS: Customer transfers the exact amount
  PayOS->>API: POST /payments/payos/webhook
  API->>API: Verify checksum, code 00, and amount
  API-->>PayOS: 200 success
  API->>API: Order paid, session completed
```

Rules enforced before the order is fulfilled:

- The webhook signature must match the checksum key. A bad signature returns 400.
- `data.code` must be `00` and `data.amount` must equal the link amount.
- A different amount is stored as `AMOUNT_MISMATCH` and the order stays unpaid.
- An unknown `orderCode` still returns 200, so payOS can confirm the webhook URL.
- A second delivery of the same successful webhook does not pay the order again.
- An open link is returned again instead of creating a second `orderCode`.
- `GET /payments/orders/{id}/payos` refreshes the link. If payOS reports `PAID` for the full amount, the order is settled even when the webhook was missed.

`make payos-sandbox` serves the same routes on `http://127.0.0.1:8787`. The checkout page can simulate a successful transfer and returns a signed webhook body.

## Registration QR

```mermaid
sequenceDiagram
  participant Phone
  participant API

  Phone->>API: POST /registration-qr/validate
  API->>API: Reject missing, expired, or revoked tokens
  API-->>Phone: Cabinet context for onboarding
  Phone->>API: POST /users
  Phone->>API: POST /wallets/users/{user_id}
```

Registration QR validation does not create the user. A token with `max_uses` is revoked after that many successful validations.

## Admin refill

```mermaid
sequenceDiagram
  actor Admin
  participant API
  participant DB

  Admin->>API: GET /admin/cabinets/{id}/inventory
  Note over Admin,API: Header X-User-Id of an admin user
  API-->>Admin: SKU, name, price, quantity
  Admin->>API: POST /admin/cabinets/{id}/refill
  API->>API: Reject refill while a session is active
  API->>DB: Increase quantities and append refill log
  API-->>Admin: Updated lines
```

Refill is the stock write path. Shopping still prices the order from the cart the Pi submits. Inventory quantities are not decremented automatically when an order is paid.

## Failure paths that leave the session open

| What happened | Order | Session |
| --- | --- | --- |
| Wallet balance is too low | `failed` | stays `pending_checkout` |
| payOS webhook amount does not match | unpaid, link `AMOUNT_MISMATCH` | stays `pending_checkout` |
| payOS link is still open | unpaid | wallet pay returns 409 |
| `unlock_failed` | none | `failed` |
| Door never closes | none | stays `shopping`, finalize returns 409 |
