# Task 3a: verified partial wallet settlement

This document records the Task 3a baseline. Its pending-session/ACK integration
section is superseded by [Task 3b settlement receipts and ACK](settlement-receipt-ack.md).

Feature defaults remain unchanged: `DEBT_SETTLEMENT_ENABLED=false`. Automatic
settlement requires both that flag and `AUTO_PAY_ON_FINALIZE=true`. No persistent
database or live session is migrated, backfilled or activated by this task.

## Verification and transaction boundary

`SessionFinalizationService` retains its existing cabinet/session authorization,
immutable final identity, sequence and complete-interaction-group checks,
authoritative cart version/items, resolved physical evidence, checkout-started
door/lock proof and unresolved-event barriers. The new settlement service is
called only after these checks, with a newly created authoritative-price order
and the verified `PAYMENT_REQUIRED` record in the same transaction.

`REVIEW_REQUIRED`, `AWAITING_EVENTS`, conflicting assertions and incomplete groups
never reach financial work. Expected financial errors roll back the financial
savepoint, leaving a retryable final. Unexpected/database failures roll back the
entire transaction. An immutable retry can safely settle after the fault clears.

Order/items, stock decrement and inventory movement, initial wallet capture,
purchase ledger, capture attempt, debt, payment state, finalized cart and final
receipt commit together in the existing `_finish()` commit. The settlement
service never commits. Unique session/order, order/type ledger, final-event and
debt/order constraints remain intact. Duplicate finals return existing settlement
without recalculating or repeating any financial operation.

## Amounts and states

All new arithmetic uses exact integer VND validated from finite integral Decimal
wallet/order values. Existing Numeric wallet and ledger columns are retained.
The gross order and wallet values must fit their existing Numeric(12,2) range.

| Wallet / order | Initial capture | Debt | Order payment | Order / Session |
|---|---:|---:|---|---|
| 50,000 / 60,000 | 50,000 | 10,000 OPEN | PARTIALLY_PAID | CONFIRMED / PENDING_CHECKOUT |
| 100,000 / 60,000 | 60,000 | none | PAID | COMPLETED / COMPLETED |
| 0 / 60,000 | none | 60,000 OPEN | UNPAID | CONFIRMED / PENDING_CHECKOUT |

A partial initial capture is a normal append-only PURCHASE ledger entry using
the stable `session-payment:<session UUID>` key. Its successful payment attempt
records only the actual captured amount, never the full order amount. A zero
capture creates neither a ledger transaction nor a successful capture attempt.
Debt original/remaining amount is the unpaid difference, linked to user, order
and session. No debt deadlines are invented; reminder/write-off jobs and their
date policies remain out of scope.

Payment transitions add UNPAID/FAILED -> PARTIALLY_PAID -> PAID. Existing
order/session transition maps and full-payment flow remain intact. Partial
captures leave the order confirmed and session pending checkout. A recovered
debt transitions the order to PAID/COMPLETED, and a pending-checkout session to
COMPLETED, only when cumulative capture reconciles to the full order total.

## Repayment, retries and locks

Task 2 still consumes only incoming top-up funds and allocates oldest debts first.
It now verifies initial capture + original debt = order total, and initial
capture + traced repayments = order total - remaining debt. Repayment movements
must be completed debits for the same wallet/user, and their allocations must
equal the ledger movement. Write-off timestamps remain intact through recovery.
Order/session state updates share the top-up's financial/idempotency commit.

Payment retry checks for a debt before locking an order and again afterward,
before even replaying an existing purchase key. Every debt-backed order uses
top-up repayment, including zero-capture and fully recovered orders. It never
enters the full-order debit path, even if the feature is subsequently disabled.
A partial-payment state without a matching debt is also rejected safely. Existing
full payments for orders without debts retain their behavior.

Finalization holds the session/final reservation, locks stock rows in UUID order
and rechecks availability, then locks the wallet before capture. A newly created
order/debt is invisible to other transactions until commit. Top-up holds wallet
-> debt -> associated order locks; session completion happens afterward. Rejecting
debt-backed payment retries before their order lock avoids the reverse-order
wallet wait. PostgreSQL uses row locks; SQLite uses existing writer reservation.
Concurrent stock consumers cannot overwrite each other's decrement.

## Migration 20261016_0018

The migration follows `0017` and adds `partially_paid` to PostgreSQL's existing
`order_payment_status` enum. SQLite's enum VARCHAR has no enforced length or type
CHECK and already stores the new label, so no table rebuild or historical row
rewrite is required. No new ledger, money columns, enum removals or backfills.

A safe downgrade keeps the unused PostgreSQL label. Downgrade refuses while any
partial-payment order or debt data exists, including paid/zero-capture debts,
because older retry logic is unsafe for those orders. Offline downgrade refuses
without an online check. All rehearsals use disposable databases. The existing
PostgreSQL fresh-bootstrap enum-creation issue remains outside scope; delta tests
build the preceding schema explicitly and verify the old label set first.

## Task 3b integration required before activation

No receipt schema, WebSocket contract, Pi, Flutter, Event Ledger or Outbox code is
changed in Task 3a. Partial/zero settlements retain the existing PAYMENT_REQUIRED
ACK. COMPLETED is returned immediately only for the existing full-payment path
(or a verified empty cart). Accepting a debt is never reported as full payment.

Verified current source requires these Task 3b changes:

- Backend `current_ack()` currently proves settlement with one purchase equal to
  the full order total. Recovery must instead validate cumulative initial capture
  plus debt allocations, including the no-initial-purchase case. It must retain
  original evidence/history while projecting current payment/debt status and
  wallet amounts, including after repayment or refund.
- The stored original partial receipt stays PAYMENT_REQUIRED after repayment in
  Task 3a. Pi `backend_client.session_final_ack()` polls recovery for this ACK,
  and `_refresh_settlement()` only replaces the stored response with COMPLETED.
  Task 3b must define any new terminal debt-accepted ACK explicitly rather than
  equating debt acceptance with payment success.
- Pi `session_controller` releases its gate and finishes restart recovery only
  on COMPLETED plus safe door/lock evidence. Partial settlement therefore keeps
  that gate closed with current code. Update and test gate/restart handling only
  after the terminal ACK contract is approved, preserving safety checks and the
  existing immutable final identity.
- Receipt/lifecycle consumers need explicit captured/outstanding amounts and
  PARTIALLY_PAID handling. Existing projection fields/events are unchanged here;
  Task 3b must handle realtime and reconnect/recovery updates without inventing
  success from wallet balance or debt acceptance.

The feature remains disabled until these compatibility changes are approved.

## Validation and changed files

Final validation: **207 focused tests passed**, including live PostgreSQL 17.
The full Backend/Pi regression suite passed with **1,043 passed, 26 skipped,
0 failed**. The unchanged skips cover optional NumPy/OpenCV dependencies and
the opt-in host benchmark. Cases include full/partial/zero-wallet settlement,
review and sequence barriers, immutable repeats, same-session finalization races,
shared-stock concurrent sessions, top-up/finalization and repayment/retry races,
six failure injection points, repayment/order rollback, refund bounds, strict VND,
feature-off behavior, native enum upgrade and safe/refused downgrade.

Only disposable SQLite files and a private PostgreSQL cluster were used. The
temporary server was stopped. Existing databases, real environment/configuration,
Pi/firmware code, Pocky 54 ± 5 g tests, Flutter work and unrelated uncommitted files
match their starting hashes. No commits, pushes, resets or live activation.

Changed existing files:

- `backend/app/models/order.py`
- `backend/app/services/state_machine.py`
- `backend/app/services/order_service.py`
- `backend/app/services/payment_service.py`
- `backend/app/services/session_finalization_service.py`
- `backend/app/services/debt_service.py`
- `backend/tests/test_debt_foundation.py`
- `backend/tests/test_debt_repayment.py`
- `docs/debt-schema.md`

New files:

- `backend/app/services/session_settlement_service.py`
- `backend/migrations/versions/20261016_0018_partial_payment.py`
- `backend/tests/test_partial_settlement.py`
- `backend/tests/test_partial_payment_migration.py`
- `docs/partial-payment-settlement.md`
