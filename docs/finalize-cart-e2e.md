# Finalize Cart End-to-End Flow

This document describes the current backend and Raspberry Pi flow from final cart submission to order creation, wallet payment, ledger entry creation, and session completion.

## Flow

1. Raspberry Pi infers a cart from cabinet sensor data.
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
9. User payment is completed separately through `POST /payments/orders/{order_id}/pay`.
10. Payment debits the wallet, creates one `wallet_transactions` purchase/debit ledger entry, marks the order paid/completed, and completes the session.

Current API contract: `finalize-cart` creates the order but does not charge the wallet. Wallet debit happens only through the payment endpoint.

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

## Side Effects

Finalize-cart creates:

- `orders`
- `order_items`
- `session_cart_snapshots`
- session status transition to `pending_checkout`

Payment creates:

- `wallet_transactions` with `transaction_type=purchase`
- wallet balance debit
- order status transition to `completed`
- order payment status transition to `paid`
- session status transition to `completed`

## Failure Cases

If wallet balance is insufficient during payment:

- No purchase ledger entry is created.
- Wallet balance is unchanged.
- Order payment status becomes `failed`.
- Session remains `pending_checkout`.

If the Pi resends finalize-cart after losing a backend response:

- Backend idempotency returns the original finalize response.
- The Pi queue item is marked `sent`.
- Order and cart snapshot counts remain one.

## Known Limitations

- `X-Correlation-ID` is stored in the Pi queue and sent to backend, but backend-wide persistence of correlation headers across orders/payments/wallet ledger is not yet implemented.
- Backend currently trusts finalized cart item price/name snapshots from the caller. A future inventory-pricing hardening step should validate SKU against cabinet inventory and price from backend data.
