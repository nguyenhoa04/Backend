# Task 7A.2 — consent integrity proposal and approval gate

Date: 2026-10-17. Branch: `feat/wallet-balance-guard-realtime`.
HEAD: `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`.

**Status: inspection, disposable design validation and existing regression
validation complete. Integration is paused for schema and API approval.**
No project application code, Flutter dependency, existing migration, environment,
or persistent database was changed. This proposal is the only new repository file.
Draft schema/service tests and synthetic approvals exist only under
`/private/tmp/vending-task7a2-proposal-ar_wha3w/`. No proposed migration has been
added to the project's migration graph; Alembic head remains `20261016_0018`.
The requested production behavior is **not yet implemented**.

## Verified gaps in the existing source

| Source | Finding |
|---|---|
| `backend/app/models/terms_acceptance.py` | Existing rows have version, optional SHA-256 and server timestamp, but no document URL snapshot or approved-document reference. Unique `(user_id, terms_version)` prevents appending another same-version row when an old row lacks verifiable evidence. |
| `backend/app/services/terms_acceptance_service.py` | Checks the configured version only, snapshots the configured hash without verifying content, and permits recording with no approved document. No approval registry/lifecycle exists. |
| `backend/app/schemas/debt.py`, `api/v1/endpoints/terms.py` | Acceptance payload contains only `terms_version`. Adding mandatory `displayed_content_hash` rejects existing version-only requests and needs an approved compatibility/rollout plan. |
| Flutter `TermsConsent`, `TermsScreen`, `DebtProvider`, `DebtRepository` | Shows a selectable URL rather than loaded document bytes; checkbox/button use version/checked state, and the request sends only the version. No content hashing or integrity gate exists. `crypto` is not a direct project dependency. |
| `backend/app/services/unlock_guard_service.py` | Debt currently precedes unpaid order; terms use legacy `TERMS_ACCEPTANCE_REQUIRED`; exceptions return the first blocker rather than every applicable blocker. |
| `backend/app/services/debt_query_service.py` | Summary exposes some eligibility reasons but has no approval lifecycle or verified-consent evidence. |
| Existing authorization paths | Reuse the guard and transaction locks, including stale pending-unlock checks; the new registry must join that transaction rather than create a separate preflight decision. |

There is no evidence supporting reconstruction of a historical URL/hash from an
old version string. Do not fill old records from today's configuration, modify
their timestamp, or declare those incomplete records verified.

## Proposed additive migration after 0018 — NOT INTEGRATED

Proposed revision slot: `20261017_0019`, subject to approval and rechecking head.
No historical migration edit is proposed. No wallet, ledger, debt, payment,
inventory or existing consent row is rewritten/backfilled.

### 1. `terms_documents`

- UUID ID and unique, nonempty, case-sensitive `terms_version`.
- Lifecycle `DRAFT`, `APPROVED`, `SUPERSEDED`, represented by a checked string to
  avoid introducing another native PostgreSQL enum lifecycle dependency.
- Immutable publication snapshot: document URL, SHA-256, exact content bytes,
  encoding profile, approver identity, approval reference and actual legal
  approval timestamp. Separate server-generated `approved_at` records publication;
  `superseded_at` preserves the later transition.
- Drafts may be edited before approval. Published content, URL, version, hash,
  approval evidence and timestamps cannot be replaced. Published/superseded
  documents cannot be deleted; superseded documents cannot become current again.
- Checks require complete publication evidence for APPROVED/SUPERSEDED. Backend
  independently hashes the exact bytes before publication; DB constraints alone
  are not claimed to calculate SHA-256.
- Partial unique index on `status WHERE status='APPROVED'` guarantees at most one
  APPROVED document on SQLite and PostgreSQL.

### 2. `terms_policy_state`

- One stable row (`id=1`) containing `current_document_id`, constant current status
  `APPROVED`, and a monotonic generation counter.
- Initial row is unconfigured: null current document, generation zero. This is
  **not an approval record**; migration creates no document or legal approval.
- Deferred composite FK `(current_document_id, current_status)` references the
  document's `(id, status)`. Once configured, pointer/generation checks prevent
  clearing current approval back to an unconfigured state.
- Database triggers reject orphan approval, invalid transitions, clearing policy
  history and nonmonotonic generation changes. The deferred FK allows the entire
  switch to commit as one transaction without exposing a temporary empty current
  version. This is one of the reasons schema approval is required.

Switch transaction: lock policy row, compare expected generation, validate and
lock draft, point state to the candidate, supersede the prior approved row,
approve the candidate, increment generation exactly once, commit. The partial
unique index, deferred FK and lifecycle guards validate the final state.
PostgreSQL uses a row lock; SQLite reserves the writer before the policy read.
Two publishers with the same expected generation yield one winner and one stale
request. The expected generation must never be silently refreshed and retried
as a new approval decision. No intermediate commit is introduced.

### 3. `terms_consent_evidence`

- New canonical verified-consent records: ID, authenticated user ID, document ID,
  accepted version, **URL snapshot**, approved SHA-256, submitted displayed hash,
  server-generated acceptance timestamp, source and available request audit data.
- Nonnullable evidence fields; displayed hash must equal the approved digest.
  Composite FK binds document ID/version/URL/hash to the published snapshot.
- Unique `(user_id, document_id)` gives idempotent acceptance without changing the
  first timestamp or audit snapshot. Index `(user_id, accepted_at)` supports history.
- UPDATE/DELETE guards make evidence append-only, including after supersession.
  References use RESTRICT; no cascading deletion of consent evidence.
- Preserve `terms_acceptances` unchanged as legacy history. New strict eligibility
  reads verified evidence rather than treating an incomplete legacy row as proof.
  Reconsent appends a new evidence record even if a legacy row has the same version;
  it does not rewrite that old row. History APIs should label legacy evidence gaps.

This separate evidence table is proposed specifically to avoid changing the old
unique constraint, overwriting old consent, or inventing historical URL/hash values.
Deploying it requires explicit approval of that source-of-truth transition.

### Upgrade, downgrade and operational controls

- Add tables/indexes/guards to a migrated `0018` database; seed only unconfigured
  policy state. No import of environment values as approved legal metadata.
- Disposable rehearsal preserves every existing table/row, including incomplete
  legacy consent and wallet/order history, and leaves their revision at `0018`
  because the proposal is exercised outside the real migration graph.
- Empty proposed schema can be downgraded safely. Once any document/evidence exists,
  downgrade refuses before dropping anything. No populated consent-history rollback.
- Restrict publication to an authenticated operator workflow with actual approval
  evidence. A supplied identity/reference string is not by itself legal approval.
- SQLite foreign keys must be enabled on every application connection; PostgreSQL
  and SQLite use dialect-specific immutable/lifecycle triggers. Raw metadata DML
  must not become a public user API. Trigger/locking design needs project review.

## Shared content integrity protocol

Proposed profile: **`utf8-plain-text-v1`**.

1. Approved artifact is `text/plain; charset=utf-8`, encoded as strict UTF-8 with LF
   line endings and no BOM/NUL. Proposed technical size cap is 1 MiB; confirm this
   cap against the actual document before integration.
2. Hash the exact HTTP response entity bytes after standard Content-Encoding
   decompression, not headers/compressed wire bytes. Request identity encoding
   where supported. No trimming, Unicode normalization, entity decoding, line-end
   conversion, replacement decoding or inferred trailing newline.
3. SHA-256 digest is lowercase hexadecimal. Visually equivalent Unicode sequences
   may have different digests; they must not be normalized to manufacture a match.
4. Flutter requests bytes, rejects invalid encoding/profile, strictly decodes the
   **same immutable byte buffer**, verifies UTF-8 re-encoding equals those bytes,
   hashes those bytes, and displays that decoded content literally using accessible
   plain text. No HTML/WebView/Markdown transformation behind the approved digest.
5. Checkbox/Accept stay disabled while loading, absent approval, on failure, on
   mismatch, or for stale document metadata. Replacing the metadata tuple
   `(document ID, version, URL, expected hash, generation)` clears checked state;
   stale async fetch results cannot restore it.
6. Send the **calculated** digest as `displayed_content_hash`, plus `terms_version`.
   Never copy the expected Backend hash into the request without hashing content.

This profile requires approval of an actual plain-text artifact. If the final
approved document is PDF or HTML, agree a separate exact-byte/viewer profile first;
do not silently convert a legally approved document and retain its original hash.

Backend independently verifies version and hash against the immutable approved
registry, verifies its approved snapshot and the server-fetched document content,
then rechecks current version/generation under the consent transaction lock before
inserting evidence. Fetch only the registry URL, never a client-supplied URL.
Use bounded HTTPS fetches outside DB/financial locks; recheck after I/O to reject
version switches during a fetch. The server must not trust a client equality check.
Before publication, independently verify the operator-approved artifact and hosted
bytes match the supplied, actually approved hash.

On malformed/altered/unavailable content: reject new consent, emit a structured
warning (reason, document ID/version, expected/observed digest when available,
request ID; no full document/token), and leave consent history unchanged. Existing
valid current evidence remains valid when a later fetch fails. Eligibility reads
durable evidence without requiring a fresh network fetch. Login, Wallet, top-up
and repayment must not acquire a document-fetch dependency.

Digest equality verifies the content identity claimed in a request; it cannot prove
that a human read the text or that an adversarial client rendered it honestly.

## API compatibility and unlock guard proposal

Mandatory hash proofs are a **breaking change for version-only consent requests**.
This is an explicit approval gate, not something to hide behind the debt flag.
Zero approved documents means no new consent, even while debt settlement is OFF.
Do not keep an insecure legacy consent-write path as a compatibility workaround.

Recommended coordinated rollout:

- Preserve existing read fields and add a nullable authoritative approved-document
  object plus generation/status/encoding/content availability. Existing configured
  version strings must be explicitly treated as legacy configuration, never approval.
  New Flutter relies on the approved object; null disables new consent. Final
  response shape needs approval so the old nonnullable version parser is respected.
- POST acceptance and registration-with-consent must include `terms_version` and
  `displayed_content_hash`. Missing proof produces a structured consent error, not
  a fabricated acceptance. Identity registration with no consent remains available
  when allowed, especially with flag OFF; old clients sending explicit incomplete
  consent need a coordinated upgrade. Login/refresh/wallet/repayment stay accessible.
- Preserve the existing error envelope and legacy financial field aliases. Add
  ordered `blockers`, `primary_reason`, `reason`, and `terms_required` to structured
  errors and eligibility summaries, including the terms flag when money is primary.
- Primary priority among the four policy blockers is exactly:
  `UNPAID_ORDER_EXISTS`, `OUTSTANDING_DEBT`, `INSUFFICIENT_BALANCE_TO_UNLOCK`,
  `TERMS_REQUIRED`. Collect every applicable blocker before choosing primary.
- For consent-primary errors, `primary_reason`/`reason` is `TERMS_REQUIRED`.
  Keep legacy `error.code=TERMS_ACCEPTANCE_REQUIRED` as a compatibility alias for
  existing Flutter. If the top-level code must also change, approve a versioned
  contract rather than silently breaking the existing parser.
- Include Backend-authoritative `debt_total`, `wallet_balance`, `minimum_balance`,
  `required_topup` where values are verified. Preserve null/explicit operational
  errors for unknown balances instead of inventing zero. Keep existing account,
  cabinet and wallet safety preconditions; do not bypass them through policy ranking.
- `required_topup=0` never determines eligibility. Missing verified consent alone
  yields false eligibility and `TERMS_REQUIRED`. Incomplete approval also blocks
  purchases when the feature is enabled.
- When unpaid/debt coexist, unpaid is primary but the response still includes debt.
  Flutter must guide debt repayment/top-up and retain the existing prohibition on
  retrying a full-order charge for debt-backed orders.
- Feature OFF preserves the existing financial/unlock rules and does not introduce
  a purchase consent requirement. It does not authorize creating unapproved consent.

Authorization must read current policy/evidence and all financial blockers inside
the transaction that creates `AUTHORIZED`, holding the policy lock through commit.
Recheck pending/stale authorizations before exposing them to Pi. Use a consistent
lock order with existing user/cabinet/wallet/debt locks; do not fetch remote content
while holding them. PostgreSQL can use a policy share lock for admission and an
exclusive lock for publication; SQLite reserves its writer. The disposable registry
prototype tests exclusive serialization, **not the integrated authorization path**.

`OrderService` and `SessionFinalizationService` already require current terms when
enabled; finalization retains a missing-consent final as retryable. Preserve their
financial/reconciliation behavior and keep consent lookup local/read-only there.
Rotating terms during an active checkout may therefore pause it until current
consent is accepted. Prefer publication while the cabinet is quiescent operationally.
Changing this to grandfather session-bound consent needs an explicit separate
policy/design decision; this proposal does not silently change checkout semantics.

## Validation actually performed

### Existing project baseline — no new feature integration

Command: `scripts/validate_debt_management.py --postgres --flutter` using the existing
Python virtualenv and installed PostgreSQL/Flutter dependencies.

- PostgreSQL fresh base -> `20261016_0018`: passed.
- Backend/Pi: **1,214 passed, 1 skipped**, 129.86 seconds. Skip: opt-in host benchmark.
  This includes the existing real Flutter/Backend/Pi loopback test, which passed.
- Flutter analyze: **no issues**.
- Standalone Flutter tests: **82 passed, 1 skipped**; its opt-in live harness runs
  separately in the combined Backend test above, rather than being counted twice.
- Combined runner exit 0; private PostgreSQL shutdown passed. Existing deprecation
  warnings remain visible. No physical camera/serial cabinet action was performed.
- Evidence: `/private/tmp/debt-validation-g2qgr258/`, including JUnit, all logs,
  `flutter-live-backend-result.json` and `results.json`.

### Temporary proposal validation — not project feature tests

Location: `/private/tmp/vending-task7a2-proposal-ar_wha3w/`.

- `proposal.py`: additive draft DDL/guards and a small registry/consent contract
  prototype. It is not registered with Alembic and not imported by the application.
- `test_proposal.py`, `proposal-tests.xml`: **29 passed** on disposable SQLite and
  PostgreSQL, 11.39 seconds. Tests cover preserved legacy rows, empty/guarded downgrade,
  no approved document, server timestamps, repeat/concurrent consent, immutable
  URL/hash/evidence, hash/stale-version rejection, structured integrity records,
  outages preserving existing validity, supersession, concurrent generation CAS,
  version change during fetch, approval rollback, primary priority, all blockers,
  zero top-up with missing consent, feature OFF and strict encoding.
- `hash_probe.dart`, `hash-vectors.json`: **12 Python/Dart vectors passed** using
  cached `crypto 3.0.7` in a temporary package configuration. Valid Vietnamese and
  distinct Unicode encodings, newline differences, invalid UTF-8/BOM/CRLF, altered
  content, unapproved state and stale metadata are covered. No project dependency
  was added and no network package installation was needed.
- The first SQLite-only prototype pass exposed a test-result conversion mistake;
  it was corrected in the temporary test helper. The final dual-database pass has
  no failures. No production assertion or test was weakened.
- Temporary PostgreSQL had a private Unix socket and no TCP listener and was
  stopped successfully. `proposal-results.json` records every command exit 0.

The prototype checks structured warning dictionaries and pure eligibility policy,
not production log handlers, authenticated APIs, actual Flutter button rendering
or complete QR authorization races. Its synthetic approval strings/URLs are labeled
TEST FIXTURE ONLY and are **not legal approval or deployment defaults**. Actual
Backend/provider/widget/API integration tests for the new requirements must be
added after approval; the green existing baseline does not certify the new flow.

## Expected implementation scope after approval

- One additive migration and models for the three proposed tables/guards; existing
  consent and financial schema/data preserved. Register models only after approval.
- Terms registry/acceptance/query services and API schemas/endpoints; registration
  proof fields; authenticated owner-scoped history; no public self-approval endpoint.
- UnlockGuardService, DebtQueryService and authorization/pending-unlock callers:
  common ordered blocker projection, compatible fields and atomic current-policy
  recheck. No payment algorithm or Pi change.
- Flutter terms repository/models/provider and content viewer, registration and
  terms screen, structured error parsing/action cards, direct hashing dependency,
  and real widget/provider tests for loading/mismatch/stale/reconnect states.
- Tests for API ownership/proof, approval concurrency, financial/guard races,
  immutable snapshots, fetch failures, legacy reads and flag-OFF compatibility.
  Re-run all Backend/Pi and Flutter checks plus disposable migration rehearsals.

## Approval requirements and missing real inputs

Request approval for the **additive three-table schema, database guards and strict
consent API rollout** above before integrating any code or migration into the project.
Review the legacy evidence source-of-truth transition, metadata response shape,
registration compatibility, plaintext profile/size limit, and current-terms behavior
during active checkout. No production migration is authorized by approving a draft.

All required real legal inputs remain unavailable:

1. Final approved document content (and approved display format/language).
2. Approver identity.
3. Approval reference.
4. Actual approval timestamp.
5. Immutable document URL.
6. Independently verified SHA-256 hash and terms version.

No real document, URL/hash, approval record or consent was invented. Both debt
flags remain false and the scheduler remains unactivated. No persistent database,
hardware, commit, push, merge or reset was used. Stop at this approval gate; Task
7A.2 integration remains pending.
