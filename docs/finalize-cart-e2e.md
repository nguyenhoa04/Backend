# Finalize Cart End-to-End Flow

This document describes the current backend and Raspberry Pi flow from final cart submission to order creation, wallet payment, ledger entry creation, and session completion.

## Flow

1. Raspberry Pi rebuilds the cart from confirmed fusion events in its local ledger;
   raw detections and raw weight readings never enter the cart directly.
2. Pi writes `POST /sessions/{session_id}/finalize-cart` to its local SQLite durable queue.
3. Pi sends the queued request with:
   - `Idempotency-Key`
   - `X-Correlation-ID`
   - final cart payload
4. Backend idempotency checks the request before business logic runs.
5. Backend validates the shopping session can finalize and that `cart_ready` was received.
6. Backend creates a `session_cart_snapshots` row for audit.
7. Backend creates one order and order items.
8. Backend moves the session to `pending_checkout`.
9. With `AUTO_PAY_ON_FINALIZE=true`, backend immediately attempts wallet payment after the order commit.
10. A successful payment debits the wallet, creates one `wallet_transactions` purchase entry, marks the order paid/completed, and completes the session.
11. If automatic payment cannot complete, finalize-cart still returns the created order. The app can top up and retry through `POST /payments/orders/{order_id}/pay`.

Current API contract: cart finalization is not rolled back by a payment problem. Automatic and manual payment both use the same payment service and ledger safeguards.

## Pi Queue Role

The Pi durable queue stores finalize-cart before HTTP send. If the backend processes the request but the Pi loses the response, the queue item remains pending locally. On replay, the same `Idempotency-Key` returns the stored backend response and avoids duplicate order/cart snapshot side effects.

## Idempotency

For `finalize-cart`:

- Same key and same body returns the stored response.
- Same key and different body returns `409 Conflict`.
- Idempotent replay does not create a second order.
- Idempotent replay does not create a second cart snapshot.

For payment:

- Same payment key and same body returns the stored payment response.
- The wallet purchase ledger entry is created once.
- Wallet balance is debited once.
- Expected failed responses are stored and replayed for the same key.
- A retry after top-up must use a new payment key.

## Side Effects

Finalize-cart creates:

- `orders`
- `order_items`
- `session_cart_snapshots`
- session status transition to `pending_checkout`

Payment creates:

- `payment_attempts` audit row
- `wallet_transactions` with `transaction_type=purchase`
- wallet balance debit
- order status transition to `completed`
- order payment status transition to `paid`
- session status transition to `completed`

## Failure Cases

If wallet balance is insufficient during payment:

- No purchase ledger entry is created.
- Wallet balance is unchanged.
- A failed `payment_attempts` row is created.
- A new order stays `unpaid` and can be retried after top-up.
- Session remains `pending_checkout`.

If the Pi resends finalize-cart after losing a backend response:

- Backend idempotency returns the original finalize response.
- The Pi queue item is marked `sent`.
- Order and cart snapshot counts remain one.

## Known Limitations

- `X-Correlation-ID` is stored in the Pi queue and sent to backend, but backend-wide persistence of correlation headers across orders/payments/wallet ledger is not yet implemented.
- Backend normalizes finalized SKU, product identity, name, price and unit weight
  against cabinet inventory. Full camera/weight evidence remains in the Pi ledger and
  is not attached to the final order.
