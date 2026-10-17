# Debt operations and activation gates

Task 6 adds automated processing and validation. It does **not** approve legal
terms, enable debt settlement, install a scheduler, or authorize physical tests.
Both `DEBT_SETTLEMENT_ENABLED` and `DEBT_PROCESSING_JOB_ENABLED` default to
`false`. The supplied systemd units are inactive templates.

## Approved timing and write-off policy

- The daily timer is **09:00 Asia/Ho_Chi_Minh**, with a persistent catch-up run
  after a missed timer activation. The executable is a one-shot command, not an
  API startup task, so API worker restarts never start duplicate schedulers.
- Milestones count complete **24-hour UTC periods** from `due_at` when present,
  otherwise `created_at`. SQLite's existing naive timestamps are interpreted as
  UTC; PostgreSQL timezone-aware timestamps are normalized to UTC. Crossing local
  midnight alone does not complete a milestone.
- `DEBT_REMINDER_DAYS=[1,3,7]` is configurable. A delayed run catches up each
  elapsed milestone once while the debt remains collectible and has never been
  written off. Duplicate configured offsets are deduplicated.
- `DEBT_WRITE_OFF_DAYS=30` is configurable. `write_off_at` **already exists** in
  migration `0016` and is a planned date, separate from actual `written_off_at`.
  Eligibility is `max(anchor + configured days, write_off_at if supplied)`.
  An explicit schedule can postpone the approved interval, not shorten it.
  No historical dates are backfilled or overwritten.
- An eligible debt becomes `WRITTEN_OFF` and receives the actual processing
  instant in `written_off_at`. It retains its original/remaining amount, due
  dates, order/session references, and all allocations. Write-off is an audit
  classification, **not forgiveness, a charge, or a wallet movement**.
- Write-off takes precedence over catching up reminders in the same run.
  `PAID`, `WRITTEN_OFF`, and debts with any historical `written_off_at` receive
  no new reminders. When a written-off debt is partially recovered, Task 2 may
  change its current status to `PARTIALLY_PAID`; its historical timestamp still
  prevents reminders and repeated write-off.
- Written-off positive balances stay in the existing outstanding-debt query,
  block purchase authorization when settlement is enabled, and can be repaid by
  the existing wallet top-up transaction.

## Notification and transaction guarantees

`NotificationRecorder` is a transactional abstraction; the provided
`PersistentNotificationRecorder` uses **existing** `debt_reminder_events` rows.
There is no new table, migration, public API, push provider, or email sender.

One logical notification is identified by debt, `elapsed-day:<offset>`, and
channel `application_log`. The existing unique occurrence and idempotency
constraints remain the final protection. A pending reservation is completed in
place; an already recorded one is never resent. `sent_at` means the local
notification was persistently recorded, and `provider_message_id` is a stable
local notification ID. It does not claim delivery to an external recipient.
The table records occurrences, not a frozen message-body/amount snapshot;
application logs contain the remaining amount at the time of recording.

Each debt gets a fresh transaction and debt-row lock. Milestone records and a
write-off either commit together for that debt or roll back. A failure on one
debt is counted, the job proceeds with other debts, and the CLI exits nonzero so
operations can retry. Batch discovery uses separate closed read transactions.
The job never takes a wallet/order/session lock after the debt lock, avoiding
a lock cycle with the existing wallet -> debts -> order/session repayment path.
The locked debt is refreshed before checking paid/write-off status.

`DEBT_NOTIFICATION` structured application logs are emitted **after commit**.
Persistent rows guarantee exactly-once logical reminders. Logs are best effort:
a crash between commit and logging can omit a log line, and reruns must not
manufacture another notification to compensate. A future external sender needs
a durable delivery protocol and approval; a database unique key cannot by
itself guarantee exactly-once email or push delivery.

## Automated verification commands

From the repository root, with PostgreSQL binaries and the existing Python and
Flutter dependencies installed:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv313/bin/python -B scripts/validate_debt_management.py --postgres --flutter
```

This command creates a private PostgreSQL cluster with no TCP listener and a
private Unix socket, plus disposable SQLite databases. It removes inherited
PostgreSQL test URLs, creates its own databases, runs the entire Backend/Pi
suite and all Flutter checks, and stops the temporary server in `finally`.
The real Flutter repository test runs against a loopback Backend over a copied
fixture database after the unchanged Pi checkout/ACK code has settled a cart.
It verifies a real rejected unlock, authenticated WebSocket receipt, wallet
repayment, duplicate top-up replay, reconnect, REST recovery, and new purchase
eligibility. No test opens a camera or serial hardware port.

Logs, JUnit results, and `results.json` remain in the printed temporary directory.
The complete historical PostgreSQL bootstrap is a **separate deployment gate**:
the runner reports a nonzero exit if it fails even when regression tests pass.
Do not label this overall command green unless every gate passes.

Without local PostgreSQL/Flutter support:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv313/bin/python -B scripts/validate_debt_management.py
cd mobile
flutter analyze
flutter test --reporter expanded
```

PostgreSQL tests and the live Flutter/Backend harness are explicitly skipped
when their disposable environments are absent. The standalone Flutter run skips
only the opt-in live Backend test; the combined runner executes that test against
its actual loopback service separately. The opt-in host performance benchmark is
not a financial acceptance gate and remains skipped without its supplied log.

## Migration and deployment constraints

The Alembic head is `20261016_0018`, after `0017` -> `0016` -> `20261008_0015`.
Task 6 adds **no migration**. Existing tests rehearse populated SQLite full-chain
upgrade and guarded downgrade/re-upgrade, plus PostgreSQL `0015` preceding-schema
fixtures and debt/payment migration deltas with historical data retained.

The existing PostgreSQL fresh-install defect is in `20260322_0001`: it explicitly
creates native enums, then table creation attempts to create `cabinet_status`
again. The runner tries `alembic upgrade head` on its new empty PostgreSQL
database to expose the actual result. Successful delta rehearsals do not repair
or validate that full historical chain. Do not manually stamp a production
database to hide the problem. A separate approved repair and full rehearsal are
required before a fresh PostgreSQL deployment.

WebSocket connection/subscription registries remain **in process**. The Docker
entrypoint uses one Uvicorn worker; the systemd backend launcher also starts a
single process. Multiple workers **or replicas** can miss live broadcasts.
REST recovery remains available, but is not equivalent to correct multi-process
fan-out. Keep one API instance until a shared broker design is implemented and
tested. Redis live caching alone does not relay these events.

Before production activation, review at least:

| Configuration/evidence | Required action |
|---|---|
| `DATABASE_URL` | Explicit intended database; verified backup/restore and Alembic revision. Never use the default relative demo database accidentally. |
| `AUTO_CREATE_TABLES=false` | Use reviewed migrations; metadata creation does not replace migration validation. |
| `DEBUG=false`, `SECRET_KEY` | Production configuration and a rotated secret, not a documented placeholder. |
| `ALLOW_LEGACY_SHARED_DEVICE_KEY=false` | Use cabinet-bound device credentials and restrict network access. |
| `AUTO_PAY_ON_FINALIZE=true` | Required for the approved automatic partial settlement behavior. |
| `MIN_WALLET_BALANCE_TO_UNLOCK` | Existing operator-approved threshold; no policy change in this task. |
| `PURCHASE_TERMS_VERSION`, `PURCHASE_TERMS_DOCUMENT_URL`, `PURCHASE_TERMS_DOCUMENT_SHA256` | Actual approved version and HTTPS content; verify exact bytes and legal/operations sign-off. No terms are invented by tests. |
| Both debt flags | Stay false until activation and scheduler operation receive separate approval. |
| Daily timer | Review paths/user/virtualenv and verify timezone with the target Linux systemd version. Templates were not installed or started. |

Read-only configuration gate (the file and approval reference must be supplied
by the responsible operator, not generated as legal approval by this project):

```bash
cd backend
../.venv313/bin/python -B -m app.cli.debt_readiness \
  --workers 1 \
  --approved-terms-file /path/to/approved/purchase-terms.html \
  --approval-reference LEGAL-OPERATIONS-APPROVAL-REFERENCE
```

The command does not connect to a database, fetch a URL, alter settings, or
validate legal sufficiency. It rejects missing approval/file, a mismatching hash,
missing content URL/hash, known development secrets, debug mode, unsafe auth, or
multiple workers. `configuration_ready=true` still requires the migration,
hosted-content, physical E2E, backup, and deployment gates above.

## Inactive daily-job templates and rollback

`deploy/systemd/smart-vending-debt-processing.{service,timer}` are templates only.
Replace their user/project/virtualenv paths on a reviewed staging/production host
after scheduler approval. No install/enable/start command was executed in Task 6.
On the target Linux host, review syntax without enabling the units:

```bash
systemd-analyze calendar '*-*-* 09:00:00 Asia/Ho_Chi_Minh'
systemd-analyze verify /path/to/reviewed/smart-vending-debt-processing.service \
  /path/to/reviewed/smart-vending-debt-processing.timer
```

Read-only job preview against an explicitly approved **disposable staging**
database, with process-local flags only:

```bash
cd backend
DATABASE_URL="$STAGING_DATABASE_URL" AUTO_CREATE_TABLES=false \
  DEBT_SETTLEMENT_ENABLED=true DEBT_PROCESSING_JOB_ENABLED=true \
  ../.venv313/bin/python -B -m app.cli.debt_daily --dry-run
```

The CLI never migrates or creates tables. With either gate off it exits before
opening a connection. The approved timer runs `python -B -m app.cli.debt_daily`
without a fabricated timestamp; actual write-off audit uses the real UTC time.

Rollback order after an approved rollout:

1. Stop new physical purchases through the existing cabinet maintenance controls
   and confirm there are no unsafe/in-flight unlocks. Preserve login and wallet
   access; do not change user status to `PAYMENT_BLOCKED`.
2. Stop/disable the daily timer and set `DEBT_PROCESSING_JOB_ENABLED=false` in the
   reviewed deployment environment. Preserve all reminder rows and write-off
   timestamps. Stopping the timer does not forgive debt or undo payments.
3. Keep a Backend version that understands debt-backed orders, partial-capture
   retry protection, and collection. Reverting to a pre-debt payment service can
   double-charge or strand debts. Turning settlement off also turns off automatic
   top-up repayment; it is not a complete recovery strategy for outstanding debt.
4. Prefer rolling back the new job/UI while retaining compatible financial
   services and schema. Reconcile current balances against the append-only ledger,
   original captures, and allocations before resuming shopping.
5. Do not downgrade/drop debt/ledger/consent schema with live records. `0017` and
   `0018` guards intentionally refuse unsafe downgrades. A backup restore needs an
   explicit incident plan that accounts for all payments accepted after backup;
   never restore a stale database and retry financial requests blindly.

## Physical E2E checklist — proposed, not executed

**Approval gate:** obtain explicit physical-test approval, approved legal terms,
an isolated staging Backend/database, test accounts, matched physical/catalog
inventory, and a responsible cabinet operator. No following hardware action is
authorized by automated Task 6 validation. Use existing calibration and firmware;
Pocky remains **54 ± 5 g**. Never seed/reset a live cabinet or erase Pi journals.

Commands below assume Bash on the respective approved host. Set values from the
reviewed staging deployment; none should identify production:

```bash
export STAGING_ROOT=/absolute/path/to/approved-staging-checkout
export STAGING_API=https://approved-staging-host/api/v1
export STAGING_DATABASE_URL=copy-the-approved-disposable-staging-database-url
export STAGING_FLUTTER_DEVICE_ID=copy-the-approved-device-id
export STAGING_USER_ID=copy-the-test-user-uuid
export STAGING_SESSION_ID=copy-the-test-session-uuid
export STAGING_CABINET_CODE=copy-the-staging-cabinet-code
export STAGING_DEVICE_CODE=copy-the-staging-device-code
read -r -s -p 'Staging customer access token: ' STAGING_ACCESS_TOKEN
read -r -s -p 'Staging device key: ' STAGING_DEVICE_KEY
```

1. **Inspect before starting hardware.** On Backend, check service logs/revision
   against the staging environment; on Pi use read-only diagnostics. Confirm the
   Pi URL/device binding points to staging and that ledger/outbox paths remain
   persistent across restarts. Do not print credential files into shared logs.

   ```bash
   cd "$STAGING_ROOT/backend"
   ../.venv313/bin/python -B -m alembic heads
   DATABASE_URL="$STAGING_DATABASE_URL" ../.venv313/bin/python -B -m alembic current
   systemctl status smart-vending-backend.service --no-pager
   journalctl -u smart-vending-backend.service -n 100 --no-pager
   # On Raspberry Pi:
   /usr/bin/python3 "$STAGING_ROOT/scripts/setup_pi_gateway.py" --check
   systemctl status smart-vending-pi-gateway.service --no-pager
   journalctl -u smart-vending-pi-gateway.service -n 100 --no-pager
   curl -fsS "$STAGING_API/device/inventory?include_weight_calibration=true" \
     -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY"
   ```

2. **Consent and access.** Run Flutter on the approved device, configure its
   staging Backend URL, and register a new test customer with the explicit current
   terms checkbox. Separately log in as an existing test customer who has not
   accepted the current version: login/Wallet/top-up must work, purchase must
   return `TERMS_ACCEPTANCE_REQUIRED`, and Pi must receive no authorization.
   Accept the current version in the app and verify server-generated acceptance.

   ```bash
   cd "$STAGING_ROOT/mobile"
   flutter devices
   flutter run -d "$STAGING_FLUTTER_DEVICE_ID"
   # From an operator terminal:
   curl -fsS "$STAGING_API/terms/current"
   curl -fsS "$STAGING_API/terms/acceptance" -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
   curl -fsS "$STAGING_API/debts/summary" -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
   ```

3. **Partial purchase.** Start with a test wallet at 50,000 VND and sufficient
   stock/prices for a confirmed 60,000 VND cart (verify actual catalog values;
   do not edit production prices to force a total). Scan, open normally, pick up
   and return products, and verify exact cart quantities/amounts. Close normally.
   After verified final weight/door/lock evidence, expect charged=50,000,
   original/current debt=10,000, payment=`partially_paid`, settlement ACK
   `COMPLETED`. Pi releases its gate only with safe closed/locked hardware.
   Flutter must show a debt receipt, not full payment success.

   ```bash
   curl -fsS "$STAGING_API/sessions/$STAGING_SESSION_ID/lifecycle" \
     -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
   curl -fsS "$STAGING_API/sessions/$STAGING_SESSION_ID/session-final" \
     -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY"
   ```

4. **Blocked new purchase.** Scan again with the same debtor. Expect a rejected
   unlock and the Vietnamese debt/top-up guidance. Check `pending-unlock` is null
   and no UART unlock is issued. Keep another test user's session out of this
   cabinet during the check.

   ```bash
   curl -sS -w '\nHTTP %{http_code}\n' "$STAGING_API/sessions/request-unlock" \
     -H "Authorization: Bearer $STAGING_ACCESS_TOKEN" -H 'Content-Type: application/json' \
     --data "{\"cabinet_code\":\"$STAGING_CABINET_CODE\"}"
   curl -fsS "$STAGING_API/device/pending-unlock" \
     -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY"
   ```

5. **Top-up and lost-response replay.** Generate one test key, retain it in the
   operator's secure test notes, and submit exactly the same request twice. A
   50,000 VND top-up against 10,000 VND debt yields PAID debt and 40,000 VND wallet.
   Both responses must reference the same TOPUP UUID; there must be one repayment
   allocation. Original receipt remains charged=50,000/original debt=10,000 while
   current remaining debt becomes zero. Confirm live receipt, airplane-mode
   reconnect, app restart, and REST recovery agree.

   ```bash
   STAGING_TOPUP_KEY="physical-e2e-$("$STAGING_ROOT/.venv313/bin/python" -c 'from uuid import uuid4; print(uuid4())')"
   curl -fsS "$STAGING_API/wallets/users/$STAGING_USER_ID/topup" \
     -H "Authorization: Bearer $STAGING_ACCESS_TOKEN" -H "Idempotency-Key: $STAGING_TOPUP_KEY" \
     -H 'Content-Type: application/json' --data '{"amount":"50000"}'
   # Repeat verbatim with the same STAGING_TOPUP_KEY; never generate a replacement
   # after a timeout until that original request is resolved.
   curl -fsS "$STAGING_API/wallets/users/$STAGING_USER_ID/topup" \
     -H "Authorization: Bearer $STAGING_ACCESS_TOKEN" -H "Idempotency-Key: $STAGING_TOPUP_KEY" \
     -H 'Content-Type: application/json' --data '{"amount":"50000"}'
   curl -fsS "$STAGING_API/debts/repayments" -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
   curl -fsS "$STAGING_API/debts/summary" -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
   ```

6. **Threshold journey.** With a separate approved test purchase producing
   10,000 VND debt and zero wallet, use a staging threshold of 20,000 VND.
   Verify required top-up 30,000; top up 10,000 with one stable key, verify required
   20,000; top up another 20,000 with a different stable key, verify purchase
   eligible and a new Pi authorization. Do not change the live threshold.

7. **Safety and recovery.** Under operator supervision, repeat a purchase while
   restarting the staging Backend or Pi during finalization. Do not interrupt a
   moving lock or manually force a door. Confirm the original SESSION_FINAL and
   durable queue identities survive; recovery obtains the same settlement and
   adds no order, inventory movement, debit, or debt. Test a controlled abnormal
   checkout using the operator's approved procedure; `REVIEW_REQUIRED` must keep
   the Pi gate closed with no charge or debt. Retain journals for investigation.

   ```bash
   # Only after specific approval for the restart scenario, on the staging hosts:
   sudo systemctl restart smart-vending-backend.service
   sudo systemctl restart smart-vending-pi-gateway.service
   journalctl -u smart-vending-backend.service --since '-10 minutes' --no-pager
   journalctl -u smart-vending-pi-gateway.service --since '-10 minutes' --no-pager
   ```

8. **Concurrency and daily processing.** Use disposable automated fixtures for
   clock advancement, day-30 write-off, concurrent jobs, and simultaneous top-ups:
   never change a real host's clock or edit historical live debt dates. Verify
   the staging daily-job preview against the persisted evidence. Written-off debt
   must block new purchases, remain repayable, and preserve `written_off_at`
   through partial and complete recovery. The tests exercising these exact races
   are included in the full runner; they do not require turning on the timer.

9. **Exit criteria.** Reconcile wallet against the append-only ledger and debt
   allocations; compare original receipt evidence before/after repayment. Ensure
   all test doors are safely closed/locked, record pending reviews, retain logs,
   and stop the staging test services as agreed. Obtain a separate production
   activation decision after all unresolved gates are closed.

## Task 6 validation on 2026-10-16

| Check | Actual result |
|---|---|
| Full Backend/Pi regressions with disposable PostgreSQL enabled | **1,170 passed, 1 skipped, 0 failed**; 84.41 seconds. The skip is the opt-in host benchmark. |
| SQLite migration/history rehearsals | Passed in the full suite, including full-chain upgrade and guarded downgrade/re-upgrade. |
| PostgreSQL debt migration deltas, repayment/finalization concurrency, and job/top-up/write-off races | Passed in the full suite against a private PostgreSQL 17 cluster, stopped after validation. |
| Live Flutter -> Backend HTTP/WebSocket -> unchanged Pi gate integration | **1 passed**, included in the Backend count; real loopback server, copied disposable database, no hardware. |
| Final `flutter analyze` | **No issues found.** |
| Full standalone `flutter test` | **82 passed, 1 skipped, 0 failed**. Its opt-in live-server case passed separately in the combined harness above. |
| Fresh PostgreSQL `alembic upgrade head` | **Failed** in existing `20260322_0001`: duplicate native enum `cabinet_status`. Deployment blocker; no migration changed. |
| Current read-only configuration gate | **Not ready**: debug mode and missing approved document URL/hash, approval reference, and approved content file. Settlement remains disabled. |
| Linux systemd calendar/unit checks and physical cabinet tests | Not run on this macOS development host; require the target Linux host and explicit physical approval. |

The initial live integration run exposed a Flutter receipt mismatch: Backend
changes current settlement state to `FULLY_PAID` after complete repayment while
retaining `debt_original`. Flutter now accepts that confirmed state only with
zero remaining debt and valid original settlement evidence. The real socket
test proves the updated paid receipt applies, stale states stay rejected, and
reconnect/REST recovery preserve original amounts. Settlement logic was not
changed. Two lint findings in the new integration test were subsequently fixed;
the final analysis and full Flutter test run above are clean.

Eight warnings in the full Backend/Pi run concern the existing Uvicorn/websockets
legacy interface. They did not fail the integration test; dependency upgrades
should retain the socket/reconnect checks.

All previously existing source work was preserved. `.env`, both existing demo
databases, Pi/firmware files, branch and HEAD remained unchanged. No scheduler
was installed or activated; no real push/email, physical testing, commit or push
occurred. The overall disposable runner correctly returned nonzero because the
separate PostgreSQL bootstrap gate failed; the regression pass count must not be
used to imply that production activation is approved.

Task 6 files:

- Configuration/default documentation: `.env.example`, `backend/app/core/config.py`.
- Job and notification abstraction: `backend/app/services/debt_processing_service.py`,
  `backend/app/services/debt_notification_service.py`.
- Operator commands: `backend/app/cli/__init__.py`, `debt_daily.py`, `debt_readiness.py`.
- Inactive schedule: `deploy/systemd/smart-vending-debt-processing.service` and `.timer`.
- Automated harness: `scripts/validate_debt_management.py`.
- Backend integration/processing tests: `backend/tests/test_debt_processing.py`,
  `test_debt_readiness.py`, `test_debt_management_e2e.py`, `test_debt_flutter_e2e.py`.
- Flutter compatibility and tests:
  `mobile/lib/features/sessions/data/models/session_lifecycle_model.dart`,
  `mobile/test/debt_management_test.dart`, `mobile/test/debt_live_backend_test.dart`.
- Documentation: `docs/debt-schema.md`, `docs/debt-operations-readiness.md`.

**Readiness assessment:** automated functionality and financial consistency
checks pass. Production activation remains blocked by the PostgreSQL fresh-install
issue (for a fresh PostgreSQL target), unapproved/unconfigured legal terms,
production configuration review, and the unexecuted physical E2E/target-host
checks. Keep both feature/job flags false pending a separate activation approval.
