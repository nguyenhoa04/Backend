# Debt foundation and automatic top-up repayment

Task 6 adds inactive daily reminder/write-off tooling using this existing schema.
See [debt operations, validation, rollback and physical E2E gates](debt-operations-readiness.md)
for the approved timing policy and current deployment constraints. Foundation-era
notes below about future jobs describe the earlier task boundary.

Migration `20261016_0016` follows `20261008_0015`. It adds four tables only.
Migration `20261016_0017` retains write-off audit through recovery and extends
the existing wallet ledger type. Task 2 adds automatic repayment from incoming
internal top-ups only when `DEBT_SETTLEMENT_ENABLED=true`. The default remains
`false`. Task 3a adds verified partial finalization and order payment state
`PARTIALLY_PAID` through migration `20261016_0018`; see
[partial settlement and Task 3b requirements](partial-payment-settlement.md).
There are no historical backfills, consent enforcement, reminder jobs or
write-off jobs, and the feature is not activated for live sessions.

## Tables and invariants

All four tables have UUID primary keys and `created_at`/`updated_at` timestamps.
Dates use SQLAlchemy `DateTime(timezone=True)` (PostgreSQL timestamptz); existing
SQLite conventions store timezone-less dates, so future services must normalize
UTC at their boundaries. No deadlines are calculated by the schema.

| Table | Data and identity |
|---|---|
| `debts` | Required `user_id` and unique `order_id`; nullable `session_id` for session-less legacy orders. Integer `original_amount`, `remaining_amount`, VND-only `currency`, `status`, optional `due_at`, scheduled `write_off_at`, actual `written_off_at`. |
| `debt_repayments` | Required debt and existing `wallet_transaction_id`, positive integer `amount`, unique allocation `idempotency_key`, and `repaid_at`. Unique `(debt_id, wallet_transaction_id)` prevents duplicate allocations while allowing one ledger movement to fund multiple debts. A later movement can repay the same debt again. |
| `debt_reminder_events` | Required debt, logical `reminder_key`, `channel`, unique `idempotency_key`, `scheduled_for`; optional `sent_at` and `provider_message_id`. Unique `(debt_id, reminder_key, channel)` reserves an occurrence before future delivery. A retry must reuse the reservation. |
| `terms_acceptances` | Required user, `terms_version`, `acceptance_source`, and `accepted_at`. Optional document SHA-256, IP address, user agent, request ID. Unique `(user_id, terms_version)` retains the first acceptance of each version; a new version gets a new row. No existing user is automatically marked as having accepted. |

Debt statuses are uppercase `OPEN`, `PARTIALLY_PAID`, `PAID`, `WRITTEN_OFF`.
They use a portable VARCHAR/CHECK enum rather than a new PostgreSQL native type.
Original debt must be positive; remaining debt is bounded from zero to original.
OPEN requires the full original balance; PARTIALLY_PAID requires a balance strictly
between zero and original; PAID requires zero. WRITTEN_OFF requires an actual
`written_off_at`; recovered `PARTIALLY_PAID` and `PAID` debts retain that timestamp.
A positive written-off balance remains collectible. Zero balances are excluded
from outstanding debt queries. Write-off scheduling and approval remain future
policy decisions; no automatic forgiveness or write-off is implemented.

New money columns are signed 64-bit BIGINT VND amounts. Python binding accepts
only `int` (excluding bool), not floats, strings, or implicit Decimal conversions.
SQL checks also reject fractional values in SQLite, whose BIGINT affinity alone
would permit them. Existing wallet/ledger Numeric/Decimal types are unchanged.
The repayment service verifies that a Decimal is finite, nonnegative, integral
and in range before explicitly converting to int; no rounding or truncation is
permitted. Incoming VND and gross credited wallet balances must also fit the
existing Numeric(12,2) ledger limit (9,999,999,999 whole VND). Native PostgreSQL
BIGINT stores integers, but SQL callers must still avoid PostgreSQL's implicit
rounding of numeric input during casts; the ORM binding rejects such input.

Foreign keys use `ON DELETE RESTRICT` to retain financial and consent evidence.
This deliberately blocks deletion of referenced users/orders/sessions/debts/ledger
entries once these records exist. No ORM cascade is added to existing entities.
Foreign keys establish existence. The repayment service additionally verifies
ownership, matching order/session/wallet references, VND currency, unpaid order
state and physical reconciliation barriers. It bounds allocations by incoming
funds and remaining debt, records their ledger reference, and changes statuses
inside the same transaction. Table checks alone do not implement settlement.

Indexes cover user/status lookup, status/due-date and status/write-off-date scans,
session lookup, repayment debt/ledger lookup, pending reminder schedules, reminder
debt lookup, and latest terms acceptance per user. Unique constraints additionally
index order, allocation/reminder idempotency, logical reminders and terms versions.

## Configuration

The real `.env` is untouched. `.env.example` documents these configurable demo
values; they are not approved production business rules:

| Setting | Default | Meaning at this stage |
|---|---|---|
| `DEBT_SETTLEMENT_ENABLED` | `false` | Opt-in top-up debt allocation; verified partial finalization additionally requires `AUTO_PAY_ON_FINALIZE=true`. |
| `DEBT_WRITE_OFF_DAYS` | `30` | Positive demo day count for a future policy; no automatic write-off. |
| `DEBT_REMINDER_DAYS` | `[1,3,7]` | JSON list of positive integer day offsets; no scheduler or delivery. |
| `MIN_WALLET_BALANCE_TO_UNLOCK` | existing `50000` | Preserved, with existing environment override behavior. |

The start date for intervals, reminder timing, delivery channel, cutoff timezone,
write-off eligibility and approval requirements are unresolved. Store explicit
dates once those policies are approved; do not derive them in model defaults.

## Checkout compatibility and later tasks

- `wallet_transactions` remains the only money ledger. `debt_repayments` rows
  allocate a ledger debit; they are not a second ledger.
- Existing `uq_wallet_transactions_order_type` allows one purchase per order/type,
  and payment/ACK code currently treats that purchase as full payment. Repeated
  debt repayment preserves this constraint: one aggregate `debt_repayment` debit
  has no `order_id` or `session_id`, and its allocations identify each debt/order.
  It is never represented as a full order purchase. PostgreSQL migration `0017`
  adds the enum label; SQLite stores it in the existing VARCHAR ledger column,
  which has no length enforcement or ledger type CHECK. No ledger rebuild is
  needed on SQLite.
- Task 3a integrates debt recovery with order/session state: PAID requires fully
  reconciled capture and zero remaining debt. Full-order retries are rejected for
  debt-backed orders even if the flag is later disabled. Receipts, cumulative
  capture ACK recovery, client handling and Pi gate release remain Task 3b work
  required before live activation; see the linked settlement document.
- Preserve REVIEW_REQUIRED/AWAITING_EVENTS barriers: neither charges nor debt may
  be created before physical reconciliation. No historical obligation is inferred
  by this migration, including from an unpaid legacy order.
- Define consent content/version identity, whether document hashes are mandatory,
  trusted audit capture and retention policy, and where to enforce acceptance.
  Do not change login access to enforce purchase eligibility.
- Define Pi checkout completion versus paid-in-full ACKs and old-client handling;
  existing COMPLETED ACKs require full settlement. Flutter must consume explicit
  partial/debt outcomes before payment behavior changes.
- A reservation prevents duplicate reminder rows; delivery after crashes also
  needs provider idempotency or a defined retry protocol. No sending is added.

## Task 1 migration and validation

Use disposable databases for rehearsal. Upgrade adds empty tables; existing tables,
ledger enum values, financial history, identifiers and totals remain unchanged.
Downgrade drops only the four new tables **if every one is empty**. It first checks
all four and refuses when financial, reminder or consent data exists. An online
connection and stopped writers are required for this safety check; offline
SQL downgrade is refused. An approved archival/forward migration is needed after
new data exists. Never use a schema rollback to erase live debt or consent.

`backend/tests/test_debt_foundation.py` exercises both ORM-created and migrated
SQLite schemas, constraints, FK enforcement, integer handling, idempotency,
reminder/terms uniqueness, and populated historical upgrade/downgrade/re-upgrade.
It also compiles PostgreSQL DDL. An optional live PostgreSQL round trip runs only
when `DEBT_SCHEMA_TEST_POSTGRES_URL` explicitly identifies an empty disposable
PostgreSQL database named `debt_schema_test_*`; it refuses a nonempty database.
The test never uses the configured application database for migrations.

Live PostgreSQL 17 testing found an existing fresh-install blocker in
`20260322_0001`: it explicitly creates native enums, then table creation attempts
`CREATE TYPE cabinet_status` again and raises DuplicateObject. That migration is
unchanged. The live debt test therefore creates a disposable fixture of the
preceding model schema and stamps **only that fixture** at `20261008_0015` before
exercising upgrade/downgrade/re-upgrade. This verifies the Task 1/2 deltas on
PostgreSQL, not the complete historical PostgreSQL migration chain. A separately
approved repair/rehearsal is needed before a fresh PostgreSQL deployment.


Task 1 validation on the development host: full Backend/Pi suite **934 passed,
26 skipped, 0 failed**, including 98 foundation cases and the live PostgreSQL 17
migration-delta test. The unchanged skips are optional NumPy/OpenCV cases and the
opt-in host benchmark. SQLite full-chain and populated-history round trips passed;
PostgreSQL preceding-schema fixture upgrade/downgrade/re-upgrade passed. All
existing data/configuration, prior Flutter work, and Pocky 54 ± 5 g tests were
preserved. Existing databases were not migrated. The temporary PostgreSQL server
was shut down after validation.

## Task 2 transaction and idempotency design

The user approved migration `20261016_0017` before implementation. It replaces
`ck_debts_write_off_audit` with:

```sql
CHECK (status != 'WRITTEN_OFF' OR written_off_at IS NOT NULL)
```

PostgreSQL receives the additive `debt_repayment` enum value. The frozen `0016`
migration, all historical money rows, and order/type uniqueness are preserved.
No application or migration automatically creates debts from historical orders.

For a new top-up:

1. Validate request idempotency identity and reserve its response record. Lock the
   user's wallet, then positive debts in `(created_at, id)` order. PostgreSQL uses
   row locks; SQLite reserves its writer through the existing locking helper.
2. Validate the selected debt's ownership, order/session references and currency.
   Refuse inconsistent, paid/cancelled orders and unresolved physical checkout
   reconciliation. A conflict rolls back the whole top-up rather than silently
   skipping an older debt and consuming a newer one.
3. Freeze the FIFO allocation plan into the new TOPUP's metadata before insertion,
   then append its full incoming credit. Existing wallet money is not consumed
   by automatic allocation. Even an empty plan is retained so a later replay
   cannot retroactively collect a newly created debt.
4. Append one aggregate `DEBT_REPAYMENT` debit for the planned amount and positive
   integer allocation rows. Update remaining debt and `PARTIALLY_PAID`/`PAID`
   status, preserving original amount, due dates and write-off timestamps.
   Task 3a additionally reconciles captured totals and updates the corresponding
   order/session payment state within this same transaction.
5. Store the completed HTTP idempotency response and commit all effects together.
   The API calls `WalletService.topup_wallet(commit=False)`; the existing response
   completion helper owns the sole commit. On failure, all staged effects roll
   back. The debt service itself never commits. Internal callers retain the
   existing service-owned commit by default, with ledger-based retry protection.
6. Publish the net session balance only after commit. The existing response keeps
   its `wallet` and `transaction` fields: wallet balance is net, transaction is
   the original gross TOPUP credit. Cart projection data is not changed.

The TOPUP transaction UUID is the stable `topup_id`. The original request key
remains on that credit. Repayment uses `debt-repayment:<topup UUID>` and allocation
uses `debt-allocation:<topup UUID>:<debt UUID>`, all within existing key limits.
Completed HTTP requests replay their exact stored response, even after more
transactions, a process restart, or a feature flag change. Reusing a key for a
different request conflicts. A repeated service top-up returns the existing
credit and never runs allocation again. Unique ledger/allocation keys remain the
final database protection, alongside wallet serialization.

An older matching PROCESSING HTTP record can be completed only when a committed,
matching TOPUP credit proves the earlier financial effect. Recovery locks and
refreshes that response record, then returns the existing credit without creating
new repayment. A PROCESSING record without durable proof remains a conflict.
No historical ledger row is modified or deleted to recover a request.

Ledger timestamps increase under the wallet lock, using integer microseconds
when the clock is equal or moves backward. This preserves the existing latest-
ledger balance reconciliation even for combined gross-credit/net-debit top-ups.

## Task 2 migration safety and validation

SQLite rebuilds only `debts`, using a savepoint and temporary FK deferral while
retaining FK enforcement. It checks the complete FK graph before and after the
rebuild and restores immediate checking before releasing the savepoint. A failed
rebuild rolls back. PostgreSQL changes the CHECK and adds the enum value within
its migration transaction; the new value is used after commit.

Downgrade `0017 -> 0016` refuses if recovered write-off audit, repayment ledger
entries or allocation rows require the new schema. A safe downgrade restores the
old CHECK without deleting any rows. PostgreSQL retains the unused additive enum
label: removing it would require rewriting a historical ledger/type. Migration
rehearsals require stopped writers and disposable databases. Offline upgrade and
downgrade are refused because their safety checks require a live connection.

Tests cover full/partial repayment, FIFO and tie ordering, written-off recovery,
prior-wallet preservation, append-only history, flag-off compatibility, stable
replay including an empty plan, concurrent distinct/same-key service and endpoint
requests, legacy response recovery, four pre-commit rollback points, loss of the
response after commit, strict money validation, ledger limits, reconciliation,
net realtime balance projection and physical review barriers. SQLite and live
PostgreSQL tests also cover populated upgrade, safe downgrade/re-upgrade and
refusal to erase recovery history. PostgreSQL rehearsals use a preceding-schema
fixture because the unchanged legacy bootstrap issue described above remains.

Task 2 validation: **164 focused tests passed**, including live PostgreSQL 17;
full Backend/Pi regression **1,000 passed, 26 skipped, 0 failed**. The unchanged
skips cover optional NumPy/OpenCV dependencies and the opt-in host benchmark.
Only disposable SQLite/PostgreSQL databases were used; the private PostgreSQL
server was shut down after validation. Existing databases were not migrated.

## Task 4 purchase guard and REST contracts

Task 4 adds no schema migration. `DEBT_SETTLEMENT_ENABLED` remains `false` by
default; when enabled, all QR authorization entry points require zero collectible
debt (including positive `WRITTEN_OFF` balances), a valid active VND wallet at
the configured `MIN_WALLET_BALANCE_TO_UNLOCK`, and acceptance of the configured
current purchase terms. The guard locks user, cabinet, wallet and debt rows in
that order. Pi pending-unlock polling repeats eligibility validation before
returning an `AUTHORIZED` session; an ineligible stale authorization is cancelled
and withheld. Authentication and wallet top-up/repayment remain available.

The structured unlock errors retain the legacy `balance`, `required` and `order_id`
details and add integer VND `debt_total`, `wallet_balance`, `minimum_balance`, and
`required_topup`, plus `currency`. The required amount is debt total plus any
minimum-balance shortfall. Debt restrictions and terms requirements are gated by
the feature flag, preserving the existing purchase behavior while it is off.

Authenticated owner-scoped APIs are:

| Method and path | Response purpose |
|---|---|
| `GET /api/v1/debts/summary` | Outstanding debt total, current wallet balance, required top-up, and purchase eligibility/reasons. |
| `GET /api/v1/debts?offset=0&limit=20` | Owner's debt records, including paid historical records, with pagination. |
| `GET /api/v1/debts/{debt_id}` | One owned debt and its complete repayment allocation history. |
| `GET /api/v1/debts/repayments?offset=0&limit=20&debt_id=...` | Owner's repayment allocations with stable top-up reference IDs. |
| `GET /api/v1/terms/current` | Current terms version, optional document hash/URL, and feature requirement state. |
| `GET /api/v1/terms/acceptance` | Current user's acceptance status and server timestamp. |
| `POST /api/v1/terms/acceptance` | Record current-version acceptance; body is `{"terms_version":"..."}`. |

Registration accepts an optional `terms_version`; when present, user creation
and acceptance are committed together with source `registration`. Existing
clients can omit it. A stale version is rejected, and repeat acceptance preserves
the original timestamp. Purchase terms are checked before order creation and
verified session finalization only when the feature flag is enabled; login and
repayment do not require acceptance. No `users.status` value is changed.

Task 5 should use the summary endpoint for purchase eligibility and top-up
guidance, current/acceptance endpoints for consent state, and debt/detail/history
endpoints for recovery after reconnect or app restart. The server's integer VND
amounts and eligibility reasons are authoritative.
