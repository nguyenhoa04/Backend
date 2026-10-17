# Task 7A.1 — Docker changes and historical migration approval gate

Date: 2026-10-17. Branch: `feat/wallet-balance-guard-realtime`.
HEAD: `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`.

**Status: Docker configuration implemented and validated; PostgreSQL historical
repair paused for explicit approval.** No historical migration was edited, no
persistent database was touched, and no service or hardware was activated.

## Applied Docker change

`docker-compose.yml` now forwards all existing debt/terms settings:

| Variable | Default when not supplied |
|---|---|
| `DEBT_SETTLEMENT_ENABLED` | `false` |
| `DEBT_PROCESSING_JOB_ENABLED` | `false` |
| `DEBT_REMINDER_DAYS` | `[1,3,7]` |
| `DEBT_WRITE_OFF_DAYS` | `30` |
| `PURCHASE_TERMS_VERSION` | `2026-10-v1` (configuration default, not legal approval) |
| `PURCHASE_TERMS_DOCUMENT_URL` | Unset |
| `PURCHASE_TERMS_DOCUMENT_SHA256` | Unset |
| `MIN_WALLET_BALANCE_TO_UNLOCK` | `50000` |

Optional document URL/hash use Compose null pass-through entries, so supplied
shell/project-env values are forwarded and absent values are not turned into
empty strings. In particular, an empty default hash would violate Backend's
SHA-256 validation. The reminder list stays a JSON string in the container
environment and is parsed by the existing Settings environment source.

Existing service definitions, SQLite volume/database URL, payment settings,
entrypoint, worker count, and scheduler installation behavior are unchanged.
This change allows explicit future environment overrides; it does not install
or start a scheduler, supply approved legal terms, or activate the feature.

Validation without a Docker daemon/service start:

- `docker compose config --quiet`: passed with Docker Compose v2.33.1.
- Empty-environment defaults: both flags false, expected timing/minimum/version,
  optional URL/hash unresolved rather than empty, existing DB/payment settings.
- Synthetic shell overrides and a temporary `--env-file`: all eight values
  forwarded correctly. Render-only true flags never started an application.
- Backend Settings parsed the rendered **environment** successfully, including
  integer reminder lists and optional hash. Constructor kwargs alone do not
  exercise environment JSON parsing, so validation used isolated subprocess envs.
- The actual current project render has both debt flags false. No containers
  were started or recreated; real environment files were not changed.

## Historical repair proposal — NOT APPLIED

Read `task7a-deployment-and-physical-e2e.md` before this proposal. The current
repository head remains `20261016_0018`. A new migration after that head cannot
repair errors that prevent fresh bootstrap from reaching it. Existing deployed
revision IDs, ancestry and recorded version rows must remain unchanged.

The following six existing migration files require approval for targeted edits:

| File under `backend/migrations/versions/` | Cause and minimal proposed change |
|---|---|
| `20260322_0001_initial_schema.py` | Nine generic enums are explicitly created, then table hooks create them again. Use native PostgreSQL `ENUM(..., create_type=False)` for these declarations, retain explicit checked creation, names and labels. |
| `20260414_0003_registration_qr_tokens.py` | Same duplicate enum pattern for registration-token status. Apply the same lifecycle ownership fix. |
| `20260511_0005_jwt_refresh_tokens.py` | PostgreSQL renames `customer` to `user`, then compares the enum to the removed `customer` label. Keep the row UPDATE on non-PostgreSQL only; review the reverse path so it never assigns an absent enum label. |
| `20260511_0006_idempotency_keys.py` | Same explicit-create/table-hook pattern in source. Apply the enum lifecycle fix and add a direct reproduction test; Task 7A did not separately reproduce this occurrence. |
| `20260512_0007_wallet_transactions_ledger_fields.py` | Text CASE result is assigned to native direction enum. Cast only the PostgreSQL expression to `wallet_transaction_direction`; preserve SQLite SQL and existing financial mappings. |
| `20260914_0011_product_catalog_and_persistent_cart.py` | Attempts to create wallet user/session FKs already introduced in `0007`; actual PostgreSQL failure on the user FK. Inspect and reuse equivalent existing FKs, create missing ones, reject conflicting definitions, and retain predecessor-owned FKs on downgrade. |

`0001` was reproduced again in this task on a new PostgreSQL 17 database:
`DuplicateObject: type "cabinet_status" already exists`. Causes beyond it retain
the verified source/temporary-copy evidence from Task 7A. No new migration copies
were patched during Task 7A.1. The latest Task 7A scratch candidate stopped at
`0011`, so successful traversal of the remaining historical chain is still
**unverified**, not assumed. Newly discovered repair scope outside these six
files would need further approval before editing additional historical migrations.

After approval, the implementation must test:

1. Original-failure reproductions and a full fresh PostgreSQL upgrade to `0018`;
   repeat upgrade is a no-op, with correct enum labels and constraint definitions.
2. Populated disposable checkpoints before affected revisions and at `0015`,
   `0016`, and `0017`; preserve identities, money, ledger history and valid FKs.
3. SQLite full-chain and populated upgrades, safe disposable downgrade/re-upgrade,
   and existing refusal of data-destroying downgrades. No real DB downgrade.
4. Matching/missing/conflicting FK cases and correct predecessor constraint
   ownership across approved migration round-trips.
5. Complete Backend/Pi regression, keeping payment logic and default flags intact.

Do not stamp past a failure, drop existing types, rebuild a live ledger, or
rewrite historical transactions to make a rehearsal pass. Fresh bootstrap is
still a deployment NO-GO until the complete repaired chain is validated.

## Actual validation results

Command, from the repository root using existing dependencies:

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  .venv313/bin/python -B scripts/validate_debt_management.py --postgres
```

The first sandboxed attempt could not allocate PostgreSQL shared memory and did
not run the tests. The approved retry created a new private socket-only cluster
and disposable SQLite databases, ran the suite, and stopped PostgreSQL successfully.

- Backend/Pi: **1,169 passed, 2 skipped, 0 failed**, 81.19 seconds.
- Skips: opt-in timed host benchmark and opt-in live Flutter/Backend harness.
  Flutter was not run or modified in this task. The 1,170-pass Task 6 baseline
  included that separate live harness; this difference is an explicit skip.
- SQLite populated full-chain upgrade/downgrade/re-upgrade: passed.
- PostgreSQL populated `0015` **preceding-schema fixture** to `0018`, safe rollback
  and re-upgrade: passed. This fixture uses metadata and stamps only its new
  disposable database; it does not establish historical full-bootstrap success.
- PostgreSQL/SQLite `0016 -> 0017` populated migration/recovery guards and partial
  payment migration tests: passed as part of the full suite.
- Fresh PostgreSQL bootstrap: **FAILED at `0001`**; unchanged blocker.
- Overall runner exit: **1**, correctly reflecting bootstrap failure despite
  a passing regression suite. Private server shutdown: **passed**.

Evidence:

- `/private/tmp/debt-validation-ryxyj_03/`: full logs, JUnit XML, bootstrap failure,
  server start/stop logs and `results.json`.
- `/private/tmp/vending-task7a1-ksb1xao_/docker-config-validation.json`: Compose
  defaults/override/Settings assertions; synthetic fixture values are not legal
  terms or deployment configuration.
- Same directory `baseline.json`: preservation manifest taken before this task's
  edits, including environment/database hashes and firmware working-tree status.

The only intended repository changes in Task 7A.1 are `docker-compose.yml` and
this report. All earlier source/database/configuration edits are preserved.
Legal terms, physical validation, single-instance deployment and backup/restore
gates from Task 7A remain open. Historical migration edits require the user's
explicit approval before work continues; feature and scheduler activation remain
separate gates.
