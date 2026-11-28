# Verified partial-payment checkout and recovery

This change completes recovery of an existing verified `SESSION_FINAL` through
`settle_verified_order()` and the existing debt/repayment services. It does not
activate a server, migrate an existing database, or approve purchase terms.

## Files changed

In `/Users/thanhhoa/Documents/Backend`, branch
`feat/wallet-balance-guard-realtime`:

- `backend/app/services/session_finalization_service.py`
- `backend/app/services/session_settlement_service.py`
- `backend/app/services/settlement_receipt_service.py`
- `backend/app/services/shopping_session_service.py`
- `backend/tests/test_partial_payment_activation.py` (new)
- `edge/pi_gateway/backend_client.py`
- `edge/pi_gateway/tests/test_checkout.py`
- `mobile/lib/features/sessions/presentation/widgets/settlement_receipt.dart`
- `mobile/test/debt_management_test.dart`
- `mobile/test/partial_payment_receipt_test.dart` (new)
- `docs/partial-payment-runtime.md` (new)

The same three Flutter files were updated in the existing
`/private/tmp/Backend-mobile-ui-redesign` worktree. No files in the separate
registration-terms worktree were changed.

## Checkout contract

| Wallet / verified order (VND) | Capture | New debt | Payment status | Session |
|---|---:|---:|---|---|
| 100,000 / 65,000 | 65,000 | 0 | `paid` | `completed` |
| 50,000 / 65,000 | 50,000 | 15,000 | `partially_paid` | `completed` |
| 0 / 65,000 | 0 | 65,000 | `unpaid` | `completed` |

Debt-backed completion returns `ack_state=COMPLETED` with
`settlement_state=SETTLED_WITH_DEBT`; completion does not claim full payment.
Zero capture produces no wallet debit. Original capture and debt evidence are
preserved after repayment; the current receipt projects remaining debt and wallet
balance. Flutter renders backend-confirmed amounts, including cumulative payment
after repayments.

Immutable final replay and `resume_committed_finalize()` can recover committed
`PAYMENT_REQUIRED`/`PAYMENT_FAILED` orders when both payment flags are enabled.
Recovery rechecks the original cart, physical close/lock evidence and current
accepted purchase terms. `GET session-final` only advertises
`settlement_retryable=true`; it never moves money. Pi replays the same outbox
payload, then still requires a safely closed and locked cabinet before releasing
its session. `REVIEW_REQUIRED` does not enter settlement.

An earlier failed full-payment attempt retains its original key and evidence.
Recovery uses the stable `session-settlement-recovery:<session UUID>` key.
Order/session/wallet/debt updates commit together. Legacy orders without verified
`SESSION_FINAL` retain their existing full-payment behavior; a legacy cart alone
cannot authorize debt.

Top-up continues repaying outstanding debts first in the existing atomic FIFO
transaction. A new unlock requires zero outstanding debt and the configured
minimum wallet balance (currently 50,000 VND).

## Runtime status and activation prerequisites

Read-only inspection on 2026-10-20 found root `.env` already sets
`AUTO_PAY_ON_FINALIZE=true`, but has no debt flag override, so
`DEBT_SETTLEMENT_ENABLED=false` applies. `DEBT_PROCESSING_JOB_ENABLED=false`
remains independent. The configured relative database resolves to
`backend/smart_vending_demo.db` when started from `backend/`; that file is at
`20261008_0015`, before the debt, repayment, partial-payment and verified-terms
migrations. No server was running during inspection.

**Do not enable settlement against that unmigrated database.** Its contents,
the actual `.env`, existing consent history and all legal draft documents were
left unchanged. No approved purchase/debt terms were supplied for activation.
TEST-ONLY approved terms are used solely inside disposable test databases.

For an explicitly selected, backed-up and reviewed runtime database, the intended
settings are:

```dotenv
DATABASE_URL=<absolute URL of the explicitly approved migrated database>
AUTO_CREATE_TABLES=false
AUTO_PAY_ON_FINALIZE=true
DEBT_SETTLEMENT_ENABLED=true
DEBT_PROCESSING_JOB_ENABLED=false
MIN_WALLET_BALANCE_TO_UNLOCK=50000
```

This block is a configuration proposal, not a loaded environment file. Before
applying it, review the migration chain through the current Alembic head, rehearse
on a disposable copy, obtain approval for any existing-database migration, and
publish/register the exact approved purchase terms with version, HTTPS URL and
SHA-256. Users must accept those terms through the existing consent flow. Never
activate a draft or seed fabricated approval to unblock purchases. The daily
debt reminder/write-off scheduler is not needed for top-up repayment and stays
disabled.

## Reproducible checks

From the repository root (using installed dependencies):

```bash
.venv/bin/python -m pytest backend/tests/test_partial_payment_activation.py backend/tests/test_partial_settlement.py backend/tests/test_session_finalization.py edge/pi_gateway/tests/test_checkout.py -q
.venv/bin/python -m pytest backend/tests edge/pi_gateway/tests -q
cd mobile
flutter analyze
flutter test --reporter expanded
```

The tests use isolated fixtures/disposable databases. They cover exact amounts,
immutable duplicates, restart recovery, injected rollback, concurrent recovery,
review/physical/consent barriers, top-up repayment and subsequent unlock policy.
Receipt widget tests include 320px width, 1.5x text and light/dark themes.
Optional PostgreSQL and live integration tests require their explicitly isolated
test environments; skipped tests are not evidence of a production deployment.

### Validation on 2026-10-20

- Full Backend/Pi run: **1,238 passed, 86 skipped**. This run started before
  the additional recovery rollback/concurrency tests were appended.
- Final focused checkout/receipt/repayment/Pi run, including those new tests:
  **229 passed, 5 skipped**. The five skips require explicitly supplied
  disposable PostgreSQL databases; no PostgreSQL concurrency claim is made.
- Main Flutter: **48 targeted passed**; full suite **110 passed, 1 skipped**.
- Existing UI-redesign worktree: **74 targeted passed**; full suite
  **164 passed, 1 skipped**. Only the receipt widget and its tests were copied
  there, preserving the existing redesign and wallet warning.
- `flutter analyze`: no issues in either Flutter worktree.
- `git diff --check`: no whitespace errors; new files checked separately.
- SHA-256 comparison against task-start snapshots: existing databases, `.env`,
  firmware and unrelated uncommitted files unchanged. No real payment, hardware
  operation, migration of an existing database, commit, push or merge occurred.

The standalone Flutter skip is the opt-in live Backend test. The full Python
suite also has opt-in PostgreSQL/live integration and optional dependency gates.
The first broad Python invocation used the wrong working directory and failed
collection (`edge` import); rerunning from the repository root produced the full
result above. One focused invocation named a nonexistent payment-test file and
collected nothing; its corrected command produced the final focused result.
