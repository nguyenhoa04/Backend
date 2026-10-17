# Task 3b: settlement receipts, realtime and Pi ACK

`DEBT_SETTLEMENT_ENABLED=false` remains the default. This change does not enable
settlement on live sessions, migrate a persistent database, implement unlock
restrictions, or change Flutter or Pi production code. Deployments still need
the Task 1–3a migrations through `20261016_0018`; Task 3b adds no migration.

## ACK and durable proof

`ack_state=COMPLETED` means **verified checkout settlement has committed**. It
permits the existing Pi gate to finish when its current physical safety checks
also pass. It does not mean the whole order was paid. Debt-backed orders retain
`partially_paid` or `unpaid` payment status and `confirmed` order status until
repayment; their ShoppingSession and finalization are now `completed`.

The shared, read-only receipt projection requires:

- Exactly one original completed purchase/debit, or none for zero capture;
  correct user, wallet, session, currency, direction and balance delta. Orphan
  session-linked captures or debts outside the matching order also block success.
- Initial capture + original debt = order total. Debt ownership/session must
  match. A debt-backed capture must have exhausted the original wallet funds.
- Current remaining debt reconciles to all traceable repayment allocations.
  Each allocation must reference its completed aggregate repayment debit and
  original TOPUP credit with matching owner, stable keys, funding metadata,
  balance deltas and aggregate allocation total.
- Consistent order/payment/debt states, immutable original receipt amounts,
  the stored resolved SESSION_FINAL, complete confirmed interaction stream and
  authoritative cart/order contents, and durable matching door/lock evidence.

Unresolved, review, inconsistent or unsafe evidence never produces a completed
ACK. Normal event waits/retryable failures retain their existing progress states.
A valid historical Task 3a `PAYMENT_REQUIRED` receipt can project `COMPLETED`
without repayment or rewriting its original payload/receipt/status. Recovery
includes `historical_ack_state` for this case. The projection never posts money,
creates debt, changes stock or rewrites ledger/finalization history.

## Additive receipt fields

POST and GET `/api/v1/sessions/{id}/session-final` retain the existing ACK keys.
Owner/staff GET `/api/v1/sessions/{id}/lifecycle` and opted-in lifecycle WebSocket
messages expose the same additive fields. Money fields below are JSON integer
VND, not Decimal strings or floats. Unverified/processing amounts may be null;
clients must not interpret null as zero or payment confirmation.

Example immediately after 50,000 VND pays toward a 60,000 VND order:

```json
{
  "ack_state": "COMPLETED",
  "total": 60000,
  "charged": 50000,
  "debt_original": 10000,
  "debt_remaining": 10000,
  "debt_id": "<debt UUID>",
  "settlement_state": "SETTLED_WITH_DEBT",
  "payment_status": "partially_paid",
  "wallet_balance_after": 0
}
```

| Field | Meaning |
|---|---|
| `total` | Original authoritative order total |
| `charged` | Original wallet capture, excluding later repayments |
| `debt_original` | Original debt created at checkout, zero for full capture |
| `debt_remaining` | Current collectible outstanding amount |
| `debt_id` | Original debt UUID; null when no debt was created |
| `settlement_state` | `FULLY_PAID`, `SETTLED_WITH_DEBT`, or `REVIEW_REQUIRED`; null while unsettled |
| `payment_status` | Current Backend order payment status; existing lowercase enum |
| `wallet_balance_after` | Original wallet balance immediately after checkout capture |

After that debt is repaid, `charged=50000`, `debt_original=10000`, `debt_id`,
`total=60000` and `wallet_balance_after=0` remain unchanged. Only current debt and
payment state change: `debt_remaining=0`, `payment_status=paid`,
`settlement_state=FULLY_PAID`. The stored original receipt remains exactly as
committed. Existing `wallet_balance` remains the current balance, independent
of the original `wallet_balance_after`. A later refund retains the original
capture evidence and reports the existing explicit `refunded` payment status.

## Commit, WebSocket ordering and REST recovery

The existing `/api/v1/ws/sessions/{id}/temp-cart` endpoint and authentication
message remain compatible. Clients opt in with `include_lifecycle=true`;
`session.status.snapshot` and `session.status` retain their existing envelopes
and gain the receipt fields. TempCart and `session.balance` contracts are
unchanged. Existing cart updates remain independent from settlement updates.

Finalization publishes after its sole successful database commit. Repayment
increments each affected session's durable `checkout_version` in the same
transaction as TOPUP, aggregate debit, allocations, wallet, order and idempotency
response. Completed sessions also receive postcommit lifecycle events. A failed
commit emits no settlement result; HTTP idempotency replay does not repay or
advance the revision again.

`lifecycle_version` orders financial lifecycle snapshots. Snapshot subscription
and live delivery share a per-session lock. Each socket drops duplicate/older
revisions, including late unversioned messages after a versioned snapshot. Legacy
unversioned messages use their snapshot timestamps. Locks are weakly held so the
registry does not retain every completed session. The existing hub is still
in-process: multi-worker fan-out would require the project's planned shared
transport. Socket delivery is best effort; REST is the recovery authority.

After reconnect, authenticate again and consume a fresh lifecycle snapshot. After
app restart, recover the known session ID from persisted app state or its order,
then GET `/api/v1/sessions/{id}/lifecycle` for current receipt/payment state.
The cabinet-authenticated session-final GET remains the Pi recovery API. A
completed checkout is no longer returned as an active session, so debt receipts
must not depend only on active-session lookup.

## Unchanged Pi recovery

The current Pi source already gates on `ack_state=COMPLETED`, not order payment
status, and also requires a confirmed lock, no abnormal events, and current
closed/locked hardware before releasing an active local checkout gate. Its
immutable SESSION_FINAL and unlimited durable delivery retries are unchanged.

Integration tests execute those actual components with disposable local stores
and the real Backend API: partial/zero capture, lost HTTP response after commit,
restart with an unacknowledged final, historical cached `PAYMENT_REQUIRED` ACK
refresh, safe-hardware gate checks, and review ACK refusal. Retrying the same
final event creates no duplicate order, capture or debt. Completed Backend
sessions can be recovered from the Pi's durable final even when active lookup
returns none. At startup an already persisted completed ACK needs no financial
retry; the existing independent hardware admission checks remain in force.

## Required Task 5 Flutter work and activation limits

- Add nullable integer receipt fields and preserve the existing WebSocket model
  contract. Keep the last accepted lifecycle revision per session and discard
  stale messages; use REST after reconnect/restart and persist receipt identity.
- Show checkout completion separately from payment confirmation. A completed
  session with `SETTLED_WITH_DEBT` is still unpaid/partially paid; never show a
  full-payment success solely from `completed` or the Pi ACK.
- Present original total/capture/debt and current remaining debt separately.
  Keep the checkout-time wallet balance distinct from the current wallet.
- Debt-backed payment recovery uses top-up repayment, not the existing full-order
  retry. Render review/awaiting/finalizing/payment-failed progress from Backend
  lifecycle data and do not infer financial status from local wallet arithmetic.
- A fully funded purchase requires explicit Backend `paid` confirmation; handle
  `refunded` explicitly even though the original checkout was fully funded.

Task 4 purchase admission/debt restrictions and Task 5 Flutter presentation are
still pending. Keep the feature off until those integrations and activation are
reviewed. No hardware-in-the-loop test was performed; Pi compatibility here uses
the actual software components with simulated hardware confirmations.

## Task 3b file inventory

Changed existing files (relative to the preserved Task 3a working tree):

- `backend/app/api/v1/endpoints/session_cart_realtime.py` — synchronize lifecycle
  snapshot subscription with live delivery.
- `backend/app/api/v1/endpoints/wallets.py` — postcommit repayment lifecycle publish.
- `backend/app/schemas/session_lifecycle.py` — additive receipt fields.
- `backend/app/services/debt_service.py` — durable lifecycle revision on repayment.
- `backend/app/services/session_cart_realtime.py` — ordered snapshot/live delivery.
- `backend/app/services/session_finalization_service.py` — proven ACK and receipt.
- `backend/app/services/session_lifecycle_service.py` — shared receipt projection.
- `backend/app/services/session_settlement_service.py` — complete settled checkout
  independently of the outstanding order payment.
- `backend/app/services/wallet_service.py` — postcommit affected-session publication.
- `backend/tests/test_authoritative_cart_version.py` — verify additive recovery
  fields while retaining exact stored-history/no-payment assertions.
- `backend/tests/test_partial_settlement.py` — update checkout/ACK expectations,
  preserving monetary, stock, idempotency and rollback checks.
- `docs/partial-payment-settlement.md` — mark Task 3a's integration notes historical.

New files:

- `backend/app/services/settlement_receipt_service.py` — shared read-only proof.
- `backend/tests/test_settlement_receipt.py` — receipts, corrupt/orphan evidence,
  repayment, REST/realtime, ordering, commit failures and feature-off cases.
- `backend/tests/test_settlement_pi_compatibility.py` — real unchanged Pi gate and
  recovery components integrated with the Backend API using disposable stores.
- `docs/settlement-receipt-ack.md` — contract, validation and pending integration.

## Final validation

- Full Backend/Pi regression: **1,086 passed, 26 skipped, 0 failed** (76.28 s).
- Focused debt/schema/settlement/receipt/Pi compatibility tests: **250 passed,
  0 failed**, including live PostgreSQL (32.64 s).
- The 26 existing skips are optional NumPy/OpenCV tests and the opt-in host
  benchmark. No new tests were skipped in the PostgreSQL-enabled final suite.
- Disposable SQLite and private socket-only PostgreSQL 17 databases exercised
  upgrade, safe downgrade, populated-history preservation and downgrade refusal
  guards. No new migration; Alembic head remains `20261016_0018`. The private
  PostgreSQL server was stopped successfully.
- The first full run found one exact-response assertion that needed the new
  additive fields. Its historical payload/receipt and no-payment assertions
  remain intact. There are no remaining regression failures.
- Task 3b scoped diff/whitespace and Python syntax checks pass. The repository-wide
  diff check still reports an unrelated, pre-existing trailing space in
  `scripts/seed_demo.py:95`; that file was preserved byte-for-byte.
- Starting-file hashes match outside the 12 deliberately modified Task 3b files;
  four files are new. Existing databases, environment/configuration, Pi tests and
  source (including Pocky 54 ± 5 g), Flutter changes, unrelated work and firmware
  status are unchanged. Branch/HEAD remain
  `feat/wallet-balance-guard-realtime` /
  `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`. No commit, push, reset or live activation.

Local test artifacts are in the disposable run directory
`/var/folders/3n/5vmnyvgj1w90cj1035js8xnr0000gn/T/vending-settlement-receipt-32fhbov4/`:
`full.log`, `full.xml`, `postgres-focused.log`, `postgres-focused.xml`,
`baseline.json`, and `task3b-files.json`.
