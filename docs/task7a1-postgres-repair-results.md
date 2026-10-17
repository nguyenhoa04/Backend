# Task 7A.1 approved migration repairs — results and additional approval gate

**Completion update (2026-10-17): the subsequently approved `0014` predicate repair
is applied and all validation now passes. See “Final completion validation” below.
The earlier failed results and approval request are retained as historical evidence.**

Date: 2026-10-17. Branch: `feat/wallet-balance-guard-realtime`.
HEAD remains `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`.

**The six approved repairs are applied. Fresh PostgreSQL bootstrap now passes
through `20261016_0018`. Task 7A.1 remains incomplete because populated upgrade
tests expose an additional historical defect in `0014`; work stops for approval.**
No additional historical migration, migration environment, schema revision,
payment behavior, database/configuration file, Pi, Flutter or firmware was changed.
Both debt flags remain false; no scheduler, Docker service or hardware was started.

## Exact applied changes

All paths below are under `backend/migrations/versions/`. Revision IDs,
`down_revision`, dependencies and existing enum labels are preserved.

| Migration | Applied repair |
|---|---|
| `20260322_0001_initial_schema.py` | Nine declarations now use PostgreSQL `ENUM(..., create_type=False)`. The existing explicit `.create(checkfirst=True)` owns native enum creation, avoiding duplicate table-hook creation. SQLite retains its non-native column semantics. |
| `20260414_0003_registration_qr_tokens.py` | Same enum lifecycle ownership fix for `registration_qr_token_status`; existing checked create/drop retained. |
| `20260511_0005_jwt_refresh_tokens.py` | Row UPDATE runs only on non-PostgreSQL; native rename already changes PostgreSQL values/defaults. Downgrade renames the native label before using `customer`, preserves unused additive `operator` label and enum identity, and refuses downgrade while any operator users exist. No role is silently remapped. |
| `20260511_0006_idempotency_keys.py` | Same lifecycle ownership fix for `idempotency_key_status`; existing checked create/drop retained. |
| `20260512_0007_wallet_transactions_ledger_fields.py` | PostgreSQL casts the original credit/debit CASE result to `wallet_transaction_direction`; SQLite retains the original CASE semantics. Existing ledger amounts, direction mappings and backfill rules are unchanged. |
| `20260914_0011_product_catalog_and_persistent_cart.py` | Validates wallet user/session FK definitions before DDL. Reuses equivalent existing constraints, including renamed equivalents; creates only missing FKs; rejects conflicting definitions instead of suppressing errors. Downgrade retains those predecessor-owned `0007` constraints, including repaired legacy omissions. |

No enum is destructively rebuilt. New enum labels are not added to `0001` to
mask a later error. The `0011` change neither deletes legacy duplicate constraints
nor rewrites money/history to normalize an unexpected database.

New file `backend/tests/test_historical_migration_repairs.py` adds 40 actual-chain
SQLite/PostgreSQL cases: no stamped bootstrap, fresh head/replay, native CREATE
TYPE counts, empty initial downgrade, existing orphan-type reuse, populated
checkpoint upgrades, immutable ledger/order snapshots, role identity/refusal,
ledger round-trip, and present/missing/renamed/conflicting FK paths. The conflicting
FK test verifies refusal before catalog DDL. No test is weakened, skipped or marked
expected-failure to hide the newly exposed defect.

## Validation evidence

Commands used existing dependencies and newly created disposable databases only:

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  .venv313/bin/python -B scripts/validate_debt_management.py --postgres
docker compose config --quiet
```

The sandbox initially blocked PostgreSQL shared memory; the approved retry used a
private PostgreSQL 17 cluster with no TCP listener. Every private server was
stopped successfully. Existing persistent SQLite/PostgreSQL databases were not
connected to or migrated.

| Check | Actual result |
|---|---|
| Real PostgreSQL base -> all 18 revisions -> `0018` | PASS; no skipped/stamped revisions, independently confirmed by fresh-chain tests |
| Repeated head upgrade / native enum creation count | PASS |
| Full original Backend/Pi suite before adding new cases | 1,169 passed, 2 skipped, 0 failed (80.66 s) |
| Final full suite including 40 new cases | **1,199 passed, 10 failed, 2 skipped**, 108.55 s |
| New SQLite cases | 20 passed, including populated checkpoint upgrades and controlled downgrade/re-upgrade |
| New PostgreSQL cases | 10 passed; 10 populated-path cases failed at the same `0014` enum-use barrier |
| Existing PostgreSQL populated `0015` preceding-schema fixture -> head / safe rollback / re-upgrade | PASS; this fixture is not historical bootstrap proof |
| Existing debt/payment/idempotency/concurrency/safety regressions | PASS; no failures outside the new historical migration test file |
| Docker defaults / shell overrides / temporary env-file / Backend env parsing | PASS; actual project render still has both flags false; no services started |
| Final overall validation runner | Exit **1**, correctly reflecting the ten failures; PostgreSQL cleanup exit 0 |

The two skips are the opt-in timed host benchmark and live Flutter/Backend
harness. Flutter was neither run nor modified. SQLite inventory fixture paths
emit 24 Python sqlite3 datetime-adapter deprecation warnings; these are not
suppressed and are not the failure cause.

Final logs and JUnit: `/private/tmp/debt-validation-wa5rjt25/`.
Earlier successful bootstrap/original suite: `/private/tmp/debt-validation-yv5e2709/`.
Preservation manifest: `/private/tmp/vending-task7a1-repair-igqvvsg4/baseline.json`.
Docker render assertions: `/private/tmp/vending-task7a1-ksb1xao_/docker-config-validation.json`.

## Newly verified blocker: approval needed for 0014

`20260928_0013_sensor_fusion_product_metadata.py` adds `product_interaction` to
native `device_event_type`. The next revision,
`20261006_0014_onset_cart_version.py:16`, immediately executes:

```sql
SELECT id, payload_json FROM device_events WHERE event_type = 'product_interaction'
```

The existing Alembic environment runs the whole requested upgrade in one
transaction. When the enum already exists from a committed earlier revision,
PostgreSQL rejects constructing the newly added enum value before commit:

```text
psycopg.errors.UnsafeNewEnumValueUsage:
unsafe use of new value "product_interaction" of enum type device_event_type
HINT: New enum values must be committed before they can be used.
```

Every final failed test contains that exact error in `0014`. Fresh bootstrap
passes, but it is insufficient evidence for existing deployments. The new
parameterized tests start with committed populated `0001` history and request
their checkpoint followed by head. For later checkpoints (`0015` and beyond),
failure occurs while constructing the checkpoint, before it is reached; these
cases do **not** prove an already-deployed `0015` database fails its debt delta.
The existing independently constructed `0015` fixture delta passes. After repair,
prepare checkpoint fixtures one revision at a time as well, then test the final
requested multi-revision upgrade unchanged, to distinguish those boundaries.

### Proposed minimal additional repair — NOT APPLIED

Approve changing only the predicate in historical `0014`:

```diff
- SELECT id, payload_json FROM device_events WHERE event_type = 'product_interaction'
+ SELECT id, payload_json FROM device_events WHERE CAST(event_type AS TEXT) = 'product_interaction'
```

This reads existing enum values as text instead of constructing the uncommitted
new enum label. It preserves which existing rows are selected and avoids an
intermediate commit, global transaction-policy change, enum rebuild, data rewrite
or new schema revision. SQLite's stored text comparison remains equivalent.
The candidate still requires approval, implementation and disposable validation;
it has not been applied or claimed to pass. `0013`, `0014` and `migrations/env.py`
remain byte-for-byte unchanged in this task.

After approval: apply that targeted `0014` repair, refine preparation of actual
existing-checkpoint fixtures without bypassing any tested upgrade, rerun all
historical/money/concurrency regressions and confirm fresh bootstrap remains green.
If another historical change is needed, stop again before editing its file.

## Readiness and stop condition

Migration deployment remains **NO-GO** until populated upgrade failures are
resolved and the complete suite passes. Approved terms/version/URL/hash, actual
deployment/backup/restore verification, single-instance WebSocket topology and
operator-approved physical E2E gates also remain open. The previous Docker
forwarding change is preserved, with settlement and job flags false by default.

No persistent data, Pi/Flutter/firmware changes, activation, physical tests,
commit, push, merge or reset occurred. Task 7A.2 is not started. Work stops for
approval of the additional `0014` predicate repair.

## Final completion validation — approved 0014 repair

The user approved the additional targeted repair. The **only production source
change in this follow-up** is the affected comparison in
`backend/migrations/versions/20261006_0014_onset_cart_version.py`:

```sql
WHERE CAST(event_type AS TEXT) = 'product_interaction'
```

No other historical migration was edited in this follow-up. Revision ID,
dependencies, migration environment, transaction boundaries and all other `0014`
logic are unchanged. There is no intermediate commit, enum rebuild, schema
addition, historical-record deletion or financial behavior change.

`backend/tests/test_historical_migration_repairs.py` now also covers a committed,
populated `0013` database with two product interactions, a legacy door event and
an existing cart. Four added cases (SQLite/PostgreSQL, valid/duplicate identities)
verify valid `0013 -> 0014 -> 0018` upgrades and refusal of duplicate historical
identities before any DDL. Event IDs/timestamps/payloads, cart identity/content,
and financial snapshots are preserved. Only the existing intended backfills
(`event_id`, `cart_version=1`) are introduced. Legacy door events are not wrongly
included in the product-event backfill. Rejected duplicates leave the revision
at `0013` and both new columns absent.

The original ten failing parameterized cases were left unchanged. JUnit comparison
against the previous run confirms **all ten pass, with no skip/xfail substitution**.

| Final check | Result |
|---|---|
| PostgreSQL fresh base -> `20261016_0018` | PASS, every historical revision executed, no stamp/skip |
| Populated real checkpoints -> head | PASS for all original cases, including committed early enums |
| Explicit populated `0013 -> 0014 -> head` | PASS, existing events/cart/financial records preserved |
| Controlled safe downgrade/re-upgrade and existing data-loss guards | PASS |
| Historical migration suite | **44 passed**: 22 SQLite, 22 PostgreSQL |
| Full Backend/Pi regression suite | **1,213 passed, 2 skipped, 0 failed**, 111.82 seconds |
| Focused SQLite validation (including existing 0014 tests) | 24 passed, 22 other-dialect cases deselected |
| Docker configuration/defaults/forwarding/Backend environment parsing | PASS; no Docker service started |
| Final combined runner | Exit **0**; bootstrap 0, regression 0, private PostgreSQL shutdown 0 |

The two skips remain the opt-in host benchmark and opt-in live Flutter/Backend
harness. Flutter was not run or changed. The 24 existing sqlite3 datetime-adapter
deprecation warnings remain visible; none is a test failure. No unsupported
PostgreSQL migration cases were skipped in this combined run.

Final command:

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  .venv313/bin/python -B scripts/validate_debt_management.py --postgres
```

Evidence:

- `/private/tmp/debt-validation-hqoyj8bt/`: full bootstrap log, Backend/Pi log,
  JUnit XML, private PostgreSQL lifecycle logs, and successful `results.json`.
- `/private/tmp/vending-task7a1-0014-5k2dujno/final-test-results.json`: explicit
  previous-failure comparison and 44-case migration results.
- Same directory `baseline.json`: preservation manifest from before this follow-up;
  `readiness-current.json`: read-only local configuration assessment.

This follow-up modifies only `0014`, the historical migration test file, and this
results report. Previously approved six-migration repairs and Docker forwarding,
all other uncommitted source, persistent databases/environment files, Pi, Flutter,
firmware, HEAD and revision identities are preserved. Both effective local flags
and the current Docker render remain false; no scheduler was enabled.

**Task 7A.1 automated migration/Docker work is complete. Production activation is
still NO-GO.** The read-only readiness command still exits 2 because local DEBUG
is true and approved terms URL/hash/file/approval reference are missing. Actual
deployment configuration, backups and disposable restore proof, one API instance,
funding controls and approved physical E2E remain separate gates. No real database
was migrated and no physical test, activation, commit, push, merge or reset occurred.
Task 7A.2 is not started. Stop here for user review.
