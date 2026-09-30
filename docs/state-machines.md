# Domain State Machines

The backend keeps lifecycle rules in `backend/app/services/state_machine.py`. Services must use these helpers for business status changes instead of assigning status fields directly.

## QR Access Tokens

Stored states:

- `valid`: token was created and can still be consumed.
- `used`: token was consumed by a shopping session.
- `expired`: token exceeded `expires_at`.
- `revoked`: token was cancelled administratively.

Allowed transitions:

- `valid -> used`
- `valid -> expired`
- `valid -> revoked`

Enforced behavior:

- Used, expired, and revoked tokens cannot be consumed.
- Time-expired tokens are marked `expired` when validated or fetched.
- Idempotent retries of `POST /sessions/from-qr` return the stored response before a second consume is attempted.

## Shopping Sessions

Stored states:

- `active` (legacy mock-session compatibility)
- `created`
- `authorized`
- `unlocked`
- `shopping`
- `pending_checkout`
- `completed`
- `cancelled`
- `failed`

Allowed transitions:

- `created -> authorized|cancelled|failed`
- `authorized -> unlocked|shopping|pending_checkout|cancelled|failed`
- `unlocked -> shopping|pending_checkout|cancelled|failed`
- `shopping -> pending_checkout|cancelled|failed`
- `pending_checkout -> completed|cancelled|failed`

Terminal states:

- `completed`
- `cancelled`
- `failed`

Enforced behavior:

- Cart finalization requires `pending_checkout`.
- Completed, cancelled, and failed sessions cannot be finalized again.
- Session completion requires a successful order payment flow.
- `unlock_sent` currently moves an `authorized` session directly to `shopping`;
  a later `door_opened` is accepted idempotently for that shopping session.
- `door_closed` moves `shopping` or `unlocked` to `pending_checkout`. A trusted
  empty-cart payload may complete the session immediately.
- Confirmed `product_interaction` is accepted only in `shopping` or
  `pending_checkout`, so late edge reconciliation can finish before cart finalization.
- `cart_ready` is valid only in `pending_checkout` and does not itself complete the session.
- Review-required state is currently represented by edge hardware sync status and
  unresolved ledger entries; it is not a shopping-session enum value.

## Orders

Stored states:

- `draft`
- `confirmed`
- `completed`
- `cancelled`

Allowed transitions:

- `draft -> confirmed|cancelled`
- `confirmed -> completed|cancelled`
- `completed -> cancelled`

Enforced behavior:

- New cart orders are created as `confirmed`.
- Successful payment moves the order to `completed`.
- Refunding a completed order moves it to `cancelled` in the current order model.
- Cancelled orders cannot be paid.

## Payments

There is no separate payment table in the current schema. Payment lifecycle is represented by `orders.payment_status` and wallet transactions.

Stored states:

- `unpaid`
- `paid`
- `failed`
- `refunded`

Allowed transitions:

- `unpaid -> paid`
- `unpaid -> failed`
- `failed -> paid`
- `paid -> refunded`

Enforced behavior:

- Paying requires `unpaid` or `failed`.
- A paid order cannot be paid again except through the same completed idempotency response.
- A failed payment can transition to `paid` after the user tops up and retries
  with a new idempotency key; each call is recorded in `payment_attempts`.
- Refunding requires `paid`.
- A refunded order cannot be refunded again except through the same completed idempotency response.

## Idempotency

Idempotency is checked before service execution for protected endpoints. If a request with the same key and payload has already completed, the stored response is returned and no state transition is attempted.

State machines still protect non-idempotent duplicate calls and calls with different idempotency keys. This prevents duplicate QR consumption, repeated finalization, double payment, and repeated refund from silently changing statuses.
