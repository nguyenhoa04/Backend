# Wallet Ledger

The wallet ledger makes every wallet balance change auditable. The cached `wallets.balance` is the current balance read model; `wallet_transactions` is the append-only money movement history.

## Ledger Table

`wallet_transactions` is the canonical ledger table. Each entry stores:

- `wallet_id`
- `user_id`
- `transaction_type`
- `direction`
- `amount`
- `balance_before`
- `balance_after`
- `order_id`
- `session_id`
- `idempotency_key`
- `description`
- timestamps

Money uses `Decimal` in Python and `Numeric(12, 2)` in the database.

## Entry Types

- `topup`: wallet funding.
- `purchase`: order payment from wallet balance.
- `refund`: order refund back to wallet balance.
- `adjustment`: future administrative correction.
- `debit`: legacy payment type retained for old rows and compatibility checks.

## Directions

- `credit`: increases wallet balance.
- `debit`: decreases wallet balance.

## Topup Flow

`POST /wallets/users/{user_id}/topup` creates a `credit/topup` ledger entry and updates `wallets.balance` in the same database transaction. The request idempotency layer returns the stored response on retries, and the ledger row also stores the idempotency key as a secondary safeguard.

## Purchase Flow

`POST /payments/orders/{order_id}/pay` validates the order state, debits the wallet through `WalletService.purchase_from_wallet`, creates a `debit/purchase` ledger entry linked to the order and session, updates cached balance, then marks the order/session state through the state machine.

If funds are insufficient, no ledger entry is created, the wallet is unchanged, and a failed row is written to `payment_attempts`. A newly created order stays `unpaid`, so the customer can top up and retry with a new idempotency key.

Every payment call is audited in `payment_attempts` with its amount, status, wallet, idempotency key, failure code, and linked wallet transaction on success. Customers can read attempts for their own order, and admins can inspect them, through `GET /payments/orders/{order_id}/attempts`.

## Refund Flow

`POST /payments/orders/{order_id}/refund` validates that the order is paid, credits the wallet through `WalletService.refund_to_wallet`, creates a `credit/refund` ledger entry linked to the order and session, updates cached balance, then marks the order refunded through the state machine.

## Idempotency

Critical money endpoints require `Idempotency-Key`. Successful and expected failed responses are stored, so a network retry with the same key returns the same result. A customer retry after changing wallet balance uses a new key. The order row is locked while paying and the database enforces one wallet transaction per order and transaction type.

## Reconciliation

`wallets.balance` is a cached current balance. The audit source for the latest balance is the most recent `wallet_transactions.balance_after`, ordered by `created_at` and then `id`.

`WalletService.reconcile_wallet(wallet_id)` checks one wallet. `WalletService.reconcile_all_wallets()` checks every wallet and returns:

- checked wallet count
- mismatch count
- mismatches with wallet balance, ledger balance, difference, and latest transaction id

Wallets with no ledger entries are expected to have a `0.00` balance. A wallet with no ledger entries and a nonzero cached balance is reported as a mismatch.

Admins can run the read-only API check with:

`GET /api/v1/wallets/admin/reconciliation`

## Current Limitations

- There are no wallet holds or reserves yet.
- The ledger has no reversal workflow beyond full refunds.

## Future Hold/Capture/Release

A future cabinet flow can add ledger types for `hold`, `release`, and `capture`. Holds should not mutate available balance without an auditable entry, and capture should link back to the original hold and final order.
