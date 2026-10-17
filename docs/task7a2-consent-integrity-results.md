# Task 7A.2 — verified consent integration

Branch: `feat/wallet-balance-guard-realtime`. Implementation follows the explicitly
approved [proposal](task7a2-consent-integrity-proposal.md). No additional tables,
historical migration repair, payment algorithm change, or feature activation.

## Implemented behavior

New Alembic revision **`20261017_0019`**, after `20261016_0018`, adds only:

| Table | Purpose and protections |
| --- | --- |
| `terms_documents` | Exact content bytes, UTF-8 profile, version, URL/hash, actual approval identity/reference/time, server publication time and supersession history. Checked `DRAFT → APPROVED → SUPERSEDED` lifecycle; published snapshots cannot be replaced or deleted; unique version and partial unique APPROVED index. |
| `terms_policy_state` | Seeded singleton `(id=1, generation=0, current_document_id=NULL)`. No document/approval is seeded. Monotonic generation, deferred current-APPROVED foreign key and guards support an atomic switch with one current approved version. |
| `terms_consent_evidence` | New canonical consent with authenticated owner, document/version/URL/hash snapshots, displayed hash, server timestamp and request audit. Unique owner/document, snapshot foreign key, displayed-hash equality and append-only guards. |

Existing `terms_acceptances` rows stay untouched. Their original evidence remains
queryable as **legacy/unverified**, including any original hash; missing URLs,
hashes and approval information are never reconstructed. Legacy rows alone do not
satisfy the new verified-consent requirement.

SQLite application connections enable foreign keys. Both supported dialects have
lifecycle/immutability triggers. Metadata-based disposable fixtures also install
those guards, including PostgreSQL fixtures using isolated schemas. The migration
contains its own frozen guard definitions, independent of future application code.

Upgrade is additive and does not backfill financial or legal history. Empty-schema
`0019 → 0018 → 0019` is supported. Downgrade **refuses before dropping anything if
any document or verified consent exists**. Offline migration generation is refused
because history/integrity checks require a live connection. Never use a downgrade
that erases published evidence; retain the schema and use a reviewed forward fix.

## Content integrity and publication

Profile **`utf8-plain-text-v1`** hashes exact UTF-8 response entity bytes after normal
HTTP decompression. No trimming, Unicode normalization, HTML/Markdown rendering,
line-ending conversion or replacement decoding is permitted. LF, no BOM/CR/NUL,
nonempty content and a 1 MiB technical limit are enforced. Digests are lowercase
SHA-256. The real approved artifact must conform to this profile; PDF/HTML needs a
separately reviewed profile rather than an implicit conversion.

Flutter downloads from the approved HTTPS URL with a separate HTTP client, without
forwarding API bearer tokens or following redirects. It copies and hashes the
actual bytes and displays the same decoded buffer literally as selectable text.
Checkbox/acceptance submission is disabled until verification succeeds. Metadata
identity/version/URL/hash/generation changes clear consent selection; stale async
loads and logout cannot restore old verified content. Document failures show retry
guidance. Identity registration remains possible without fabricated consent when
no document is approved; login, Wallet, top-up and repayment remain accessible.

Backend verifies the submitted version/hash, stored snapshot and independently
fetched hosted bytes. Fetching for consent occurs before policy/financial locking;
current approval is rechecked under the policy lock before evidence is appended.
Registration with consent uses the same proof and transaction. Exact duplicate
acceptance requests return the original evidence/timestamp. Existing valid current
consent remains valid during later document-host failures, including duplicate
replays; eligibility does not fetch remote documents.

Integrity failures reject new evidence and produce structured warning records and
JSON log messages containing event, reason, document/version, expected/observed hash
when available, and request ID when provided. Full content and credentials are not
logged. These checks identify content, not whether a human actually read it.

Publication is an operator-only service/CLI, with no public approval endpoint.
`--expected-generation` is a required compare-and-swap decision: one concurrent
publisher wins; the other must review the new generation. All approval evidence
must come from actual legal/operations approval. A CLI argument alone is not legal
authorization. Do not run publication against a persistent store without separate
approval. Its available argument contract can be inspected without connecting:

```bash
cd backend
../.venv313/bin/python -B -m app.cli.terms_documents --help
```

A future authorized publication requires `--file`, `--version`, `--url`, `--sha256`,
`--approver`, `--approval-reference`, timezone-aware `--approval-timestamp`, and
`--expected-generation`. The supplied approved hash must match the local artifact
and independently fetched hosted content. No real artifact or approval was created.

## API contracts and compatibility

| Endpoint | Contract |
| --- | --- |
| `GET /api/v1/terms/current` | Public. Keeps old fields; adds `generation` and nullable `approved_document` with `id`, `terms_version`, `document_url`, `document_sha256`, `content_encoding`. Unconfigured means null approved object/URL/hash; the old configured version string is only a compatibility fallback. Document and generation are read in one SQL snapshot. |
| `GET /api/v1/terms/acceptance` | Authenticated current-version consent status and immutable evidence. Existing consent is recoverable through REST without a successful remote document fetch. |
| `POST /api/v1/terms/acceptance` | Authenticated; requires `terms_version` and lowercase 64-character `displayed_content_hash`. Returns canonical evidence with URL/document ID/hash/timestamp. |
| `GET /api/v1/terms/history?offset=0&limit=20` | Authenticated, owner-scoped, paginated verified and legacy history. `verified=false` never implies approved snapshots were reconstructed. |
| Registration | Omitted consent fields allow identity registration. Explicit consent must include a verified version/hash pair and commits with identity creation. |
| Debt summary / unlock | Add ordered `blockers`, `primary_reason`, `terms_required`; unlock details also include `reason` and retain financial amounts/legacy aliases. |

Consent errors use the existing error envelope: `TERMS_NOT_APPROVED`,
`TERMS_VERSION_STALE`, `TERMS_CONTENT_MISMATCH` (409), and
`TERMS_CONTENT_UNAVAILABLE` (503). Missing/malformed POST hash proofs are 422
validation errors. Incomplete explicit registration consent is also rejected
(409/422); it never silently becomes accepted consent.

The approved mandatory proof change deliberately rejects old version-only consent
writes, even with the debt feature OFF. Deploy Backend and the updated Flutter
client together; existing read fields and financial error aliases are retained.
Old environment URL/hash values no longer establish approval. The existing
configuration readiness CLI checks configuration only and cannot certify the new
registry, actual legal approval or physical readiness.

Primary purchase blockers follow exactly:
`UNPAID_ORDER_EXISTS → OUTSTANDING_DEBT → INSUFFICIENT_BALANCE_TO_UNLOCK → TERMS_REQUIRED`.
All applicable policy blockers are returned, including `terms_required` when money
is primary. Consent-primary retains `error.code=TERMS_ACCEPTANCE_REQUIRED` as the
legacy alias, with `primary_reason=reason=TERMS_REQUIRED`. Zero required top-up does
not imply eligibility. Existing account/cabinet/wallet operational errors remain
safety preconditions; unknown balance is not presented as a verified zero.

Admission locks **policy (shared) → user → cabinet → wallet → debts**, followed by
session creation/commit. Publication/acceptance use the policy's exclusive lock;
SQLite reserves its writer. Dynamic QR acquires policy before its existing early
user lock. Pending-unlock polling rechecks consent and cancels stale authorization.
Tests prove publication cannot acquire the policy lock during admission, then
verify an old pending authorization cannot be exposed after rotation. No Pi code
or hardware behavior was changed.

Feature OFF keeps the existing purchase rules. Login, wallet and repayment do not
require consent. Existing local finalization consent checks remain unchanged in
scope: rotating terms during an active checkout can pause it until renewed consent.
Publish during a quiescent period; session-bound grandfathering would need another
policy decision.

## Validation

Final command: **exit 0**, evidence retained in
`/private/tmp/debt-validation-lucvo9mm/` (`results.json`, JUnit XML and individual logs).

| Check | Final result |
| --- | --- |
| Full Backend/Pi regression | **1,279 passed, 1 skipped, 0 failed**, 151.44 seconds. The skip is the opt-in timed host benchmark; 32 existing dependency/SQLite datetime deprecation warnings remain. |
| Integrated Task 7A.2 Backend tests | **65 passed**, including both SQLite/PostgreSQL variants, standalone publication CLI and post-commit publication-result race. |
| PostgreSQL fresh bootstrap | **Passed base → `20261017_0019`**, with every historical revision executed. |
| Populated upgrades / consent preservation | **Passed** on SQLite and PostgreSQL, including `0018 → 0019` legacy snapshots and the full historical populated upgrade regressions. |
| Empty `0019 → 0018 → 0019` rehearsal | **Passed** on both databases; new schema matches model metadata. |
| Populated downgrade safety | **Passed**: refusal leaves document/consent history intact; no destructive rollback performed. |
| Flutter analyze | **Passed: no issues found.** |
| Full standalone Flutter tests | **99 passed, 1 skipped, 0 failed**. The opt-in live Backend test is skipped only in this standalone invocation. |
| Real Flutter/Backend/Pi-code loopback test | **Passed** through the Backend suite; verifies HTTP/WebSocket/REST recovery, repayment idempotency and unchanged Pi ACK handling without hardware. |
| Private PostgreSQL shutdown | **Passed**; the disposable server was stopped. |

Validation uses PostgreSQL **17.10** and SQLite **3.53.3** on this host; Docker
PostgreSQL versions and physical/mobile-device networking were not exercised.
The command creates a fresh private PostgreSQL cluster and disposable SQLite stores,
clears inherited test DB URLs, explicitly keeps both debt flags false, runs all
Backend/Pi and Flutter checks, and stops PostgreSQL in `finally`:

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  .venv313/bin/python -B scripts/validate_debt_management.py --postgres --flutter
```

New tests cover preservation of legacy rows, migration parity/roundtrip, guarded
populated downgrade, no approved document, URL/hash/timestamp snapshots, immutable
SQL evidence, stale/missing/mismatched proofs, changed/offline content and structured
warnings, duplicate/concurrent acceptance, concurrent generation CAS, version change
during fetch, failed publication/consent rollback, guard error priority, zero-top-up
with missing consent, admission locks and stale pending authorization. Flutter
covers exact-byte Vietnamese/Unicode vectors, invalid profiles/altered content,
private document downloads, displayed text, disabled buttons, stale async loads,
metadata-generation resets, consent request hashes, REST version races/recovery,
offline valid acceptance, registration without approval, and narrow layout.

Earlier validation passes were not all green: the first full run found five
PostgreSQL fixture/schema issues, corrected by schema-aware guard DDL and copying
synthetic consent snapshots through the lifecycle. The second found a deliberate
SQLite NOWAIT probe's timeout leaking through the test pool, a disabled-button
widget test missing a render frame, and three formatting lints. These were fixed
without weakening safety assertions or disabling any required test. Standalone
publication was then checked outside the test process to verify complete model
registration rather than relying on the test runner's existing imports. A later
review added a race test ensuring publication returns its own immutable document
and committed generation even when another publisher supersedes it immediately
after commit.

## Remaining approval and deployment gates

**NO-GO for legal/production activation or physical testing in this task.** Still
missing: final approved plain-text content; approver identity; approval reference;
actual approval timestamp; immutable HTTPS URL; independently verified SHA-256 and
version. No real document or approval has been invented or seeded. Synthetic
approvals exist only in explicitly labeled tests.

Before a later deployment: review the actual legal artifact, coordinate the client
rollout, back up/restore-rehearse the target database, apply the reviewed migration
only with separate persistent-store authorization, publish the approved registry
version, verify existing-user re-consent and single-process WebSocket deployment,
and complete the approved physical E2E plan. Preserve publication/consent history
on rollback; do not drop the new tables once populated. SQLite deployments must
check existing foreign-key integrity as a separate deployment gate; no historical
violations were repaired or silently ignored here.

Integration preservation evidence: the starting HEAD is unchanged; SHA-256
comparison found no changes in 120 existing database/configuration/Pi/historical
migration files, no missing source files, and the firmware worktree status is
identical. All 44 files changed during integration are listed below. The broader
repository remains dirty from earlier tasks and was not reset. The pre-existing
trailing whitespace in `scripts/seed_demo.py:95` was preserved; changed integration
files have no trailing whitespace.

Both `DEBT_SETTLEMENT_ENABLED=false` and `DEBT_PROCESSING_JOB_ENABLED=false` remain
the defaults. No scheduler/service was enabled, no persistent database was migrated,
no hardware was operated, and no commit/push/merge/reset was performed. Task 7B
remains outside this authorization.

## Files changed in this integration

The list below is relative to the Task 7A.2 integration baseline, not the repository
HEAD (which already contained extensive uncommitted work from previous tasks).

### Backend runtime

- `backend/app/api/error_handlers.py`
- `backend/app/api/v1/endpoints/auth.py`
- `backend/app/api/v1/endpoints/terms.py`
- `backend/app/api/v1/endpoints/users.py`
- `backend/app/cli/terms_documents.py`
- `backend/app/db/base.py`
- `backend/app/db/session.py`
- `backend/app/db/terms_integrity_guards.py`
- `backend/app/models/verified_terms.py`
- `backend/app/schemas/debt.py`
- `backend/app/schemas/user.py`
- `backend/app/services/debt_query_service.py`
- `backend/app/services/purchase_eligibility.py`
- `backend/app/services/shopping_session_service.py`
- `backend/app/services/terms_acceptance_service.py`
- `backend/app/services/terms_document_service.py`
- `backend/app/services/unlock_guard_service.py`
- `backend/app/services/user_service.py`

### Backend migration

- `backend/migrations/versions/20261017_0019_verified_terms.py`

### Backend tests

- `backend/tests/terms_fixtures.py`
- `backend/tests/test_debt_foundation.py`
- `backend/tests/test_debt_management_e2e.py`
- `backend/tests/test_debt_processing.py`
- `backend/tests/test_historical_migration_repairs.py`
- `backend/tests/test_partial_settlement.py`
- `backend/tests/test_verified_terms.py`
- `backend/tests/test_wallet_balance_guard.py`

### Flutter runtime

- `mobile/lib/features/auth/data/repositories/auth_repository.dart`
- `mobile/lib/features/auth/presentation/providers/auth_provider.dart`
- `mobile/lib/features/auth/presentation/screens/login_screen.dart`
- `mobile/lib/features/debt/data/models/debt_models.dart`
- `mobile/lib/features/debt/data/models/verified_terms_content.dart`
- `mobile/lib/features/debt/data/repositories/debt_repository.dart`
- `mobile/lib/features/debt/presentation/providers/debt_provider.dart`
- `mobile/lib/features/debt/presentation/screens/terms_screen.dart`
- `mobile/lib/features/debt/presentation/widgets/terms_consent.dart`
- `mobile/lib/features/debt/presentation/widgets/unlock_error_card.dart`

### Flutter tests

- `mobile/test/debt_live_backend_test.dart`
- `mobile/test/debt_management_test.dart`
- `mobile/test/helpers/debt_fakes.dart`
- `mobile/test/terms_integrity_test.dart`

### Flutter dependencies

- `mobile/pubspec.lock`
- `mobile/pubspec.yaml`

### Documentation

- `docs/task7a2-consent-integrity-results.md`
