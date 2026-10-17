# Task 7B physical E2E preflight — preparation only

**Latest: [Task 7B.3 Phase 0 operational verification](#task-7b3-phase-0--operational-verification-only).**
Decision: NO-GO. Only one future OFF baseline (P00) is proposed; no physical test,
activation, environment switch, recovery or fault action is authorized here.

Date: 2026-10-17. **NO-GO for physical execution, fault injection or debt activation.**
This is a prepared runbook, not an execution authorization. No physical scenario
below has been run. The original preflight started no Backend/Pi application
server, fault proxy, scheduler or cabinet; it created only new disposable TEST
databases for preparation, an OFF-mode API probe and backup/restore rehearsals.
Task 7B.1 subsequently ran the software-only disposable loopback integration
harness and regressions described below; it operated no physical cabinet.

This document supersedes the outdated terms, migration-head, blocker-priority and
rollback instructions in [Task 7A](task7a-deployment-and-physical-e2e.md). Current
head is `20261017_0019`; PostgreSQL historical repairs and the verified-consent
integration are covered in [Task 7A.2 results](task7a2-consent-integrity-results.md).
The last full software baseline is **1,279 Backend/Pi passed, 1 skipped** and
**99 Flutter passed, 1 skipped; analyze clean**. That is automated evidence, not
physical acceptance. The preflight itself changed no runtime logic.

**Task 7B.1 update (2026-10-17):** the approved rollback repair now enforces and
repays existing collectible debt independently of the new-debt creation flag.
See the [Task 7B.1 implementation and validation](#task-7b1-rollback-safety-repair)
section below. Earlier findings/evidence in this document are historical; their
source manifest predates this repair and must be regenerated/reviewed before
physical testing. This update grants no hardware, fault-injection or activation
approval.

**Task 7B.2 preparation closure:** see [current readiness and first-test commands](#task-7b2-readiness-closure--no-physical-execution). No physical approval is inferred.

## 1. GO / NO-GO gates

| Gate | Verified finding / remaining requirement | Status |
| --- | --- | --- |
| Reviewable build | Root branch `feat/wallet-balance-guard-realtime`, HEAD `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`; extensive modified/untracked Backend, Flutter, tests and docs. Firmware submodule HEAD/gitlink `03450219a433771e9b96d2fe265592d272ed4eeb`, branch `feat/calibration-store`, dirty. HEAD alone omits the implementation. | Reviewed working-tree artifact and manifest approval required. |
| Physical Pi / model / ESP32 provenance | `edge/pi_gateway` belongs to the root monorepo; it has no separate local revision. Actual deployed Pi revision/model, camera mappings, physical calibration and flashed binary have not been inspected. Local firmware build candidates are not flashing proof. | **NO-GO** until on-device read-only identity/evidence matches the approved artifact. |
| Flag rollback with outstanding debt | Task 7B.1 makes existing debt enforceable/queryable/repayable with creation OFF; receipt evidence remains verifiable after collection. | Automated results below; reviewed build and physical approvals still required. |
| Tenant/canary isolation | Debt toggle is process-global. No per-user/per-cabinet debt canary or admission maintenance switch was found. Cabinet-bound device auth is not a canary. | Dedicated Backend + DB + device credentials + isolated Pi stores/test cabinet + network isolation required. |
| TEST consent | A labeled UTF-8 fixture and an isolated DB are prepared, with **zero approved documents and zero acceptances**. A reachable, trusted HTTPS TEST-only immutable content URL is not supplied. | Host/verify the exact fixture and approve the TEST workflow separately before debt scenarios. Never bypass TLS/hash checks. |
| Real legal activation | Final legal content, approver identity, approval reference/time, immutable URL, SHA-256 and version remain missing. | **NO-GO for production**, independently of TEST consent. |
| Hardware baseline and securing | Actual closed/locked state, lock power-loss behavior, emergency/mechanical securing SOP, safe power controls and trained operator are unverified. | **NO-GO** until responsible hardware operator signs these off. |
| Backup boundary | Disposable SQLite/PG restore procedures are rehearsed below. Actual Backend and Pi stores, active sessions, pending Outbox and deployed service identities still need coordinated maintenance snapshots. | No persistent backup/restore or service stop performed here. |
| Software topology | WebSockets use in-process fan-out. API and application must be one process/instance, not merely one worker per replica. | Review actual deployment. No shared broadcast broker/canary added. |
| Authorization | The user authorized preflight only. | Separate explicit approval required for each hardware/fault/activation step. A CLI acknowledgement flag does not grant approval. |

A normal debt-free **feature-OFF** physical baseline may be proposed separately
once isolation, provenance, hardware safety and backup gates pass. Debt scenarios
still require review of the Task 7B.1 repair and separate physical execution approval.

### Historical OFF-mode rollback finding — remediated in Task 7B.1

**Historical pre-repair evidence; not current behavior.** Executed only against
`/private/tmp/task7b-rollback-audit-rkediltw` with both flags
**false throughout**, using the actual top-up API and owner-scoped debt APIs:

- A valid zero-capture TEST order/debt of10k remained durable/queryable.
- Top-up50k credited wallet50k; debt stayed10k and repayment allocation count stayed0.
  Identical top-up retry replayed the same original transaction/response.
- Normal unpaid debt-backed order remained blocked by `UNPAID_ORDER_EXISTS`.
- A deliberately **financially inconsistent negative fixture** (PAID order plus
  OPEN debt) is permitted by current DB constraints. With sufficient balance the
  guard allowed it because no independent debt blocker is active. This does **not**
  establish a normal settlement path that creates that inconsistent state; it
  proves the required unconditional outstanding-debt safety net is absent.
- There is no separate manual debt-payment REST route: repayment is through top-up,
  which is skipped in OFF mode. Current historical evidence is not erased, but
  collectible debt is **not repayable through the normal top-up API while OFF**.

Verified source **before Task 7B.1**: `purchase_eligibility.py` gates OUTSTANDING_DEBT on `enabled`;
`WalletService._topup_wallet` gates original debt planning/debit/allocation on the
same flag; `DebtService.repay_from_topup` returns0 when OFF. Debt GET APIs and the
unpaid-order check are not flag-gated. Existing full-order retry protection for
debt-backed orders must remain; it is not a substitute repayment mechanism.

Remediation proposed during preflight (subsequently approved and implemented in Task 7B.1): make the creation flag govern
**new partial checkout debt only**; enforce existing positive collectible debt
(including WRITTEN_OFF) on all admission/pending-unlock paths independently of it;
keep atomic FIFO repayment available from new top-ups whenever existing debt is
present. Preserve the ordered blockers, wallet→debt/order locks, original top-up
allocation decision, aggregate repayment debit, idempotency response and rollback
as one transaction. No-debt legacy OFF behavior should remain unchanged.

Debt-bearing credits require stable idempotency keys. Do not retroactively collect
from old OFF top-ups on retries or merely because a new debt/flag change appears.
Original durable allocation metadata needs a backward-compatible collection
meaning independent of the creation flag. Task 7B.1 implements this within existing
ledger JSON metadata; it needs no schema or response-shape change. Inconsistent order/debt evidence should block
admission and require review, not permit an unsafe forced collection.

Required remediation tests: normal and written-off debt block with creation OFF;
zero-debt OFF remains legacy; partial/full incoming top-ups repay FIFO under OFF;
duplicate/lost-response/flag-transition retries preserve original decisions;
concurrency/crashes never double allocate/credit; terms/login/wallet access remain
available; all Backend/Pi/Flutter regressions pass. The original rollback-probe
returned exit2 for the unsafe behavior. Task 7B.1 updates it to require repayment
and independent debt blocking and return exit0 only for that automated gate; it
never grants physical approval. The old findings JSON is retained unchanged.

## 2. Reproducible source and build identity

`git status`, root and firmware diff statistics, source entries and candidate
model/build hashes are recorded by the preparation helper. It includes tracked,
modified and Git-visible untracked source, tests, build/dependency definitions,
assets and the TEST terms bytes. Source entries are sorted; SHA-256 covers exact
bytes and executable bits. Canonical identity has no time or checkout path.

The source manifest excludes `.env`/templates, common secret/credential files,
databases, logs, generated builds/caches, symlinks and ordinary documentation.
Credential-bearing JSON is omitted. Raw secret values and patches are never
exported. Documentation/evidence templates are outside the runtime source identity
to avoid a report hashing its own digest. Private working-tree metadata records
file names/statistics only. Review source/config classification before sharing an
artifact; a content hash is not a secret scanner or a reviewed release archive.

Candidate `.eim/.onnx/.tflite/.pt`, APK/AAB and named ESP32 BIN/ELF files are hashed
**separately**, not included as generated source. Candidates can be stale and are
not attested as deployed. Supply external actual model/build paths explicitly on
the Pi. No model was downloaded, model inference started, firmware built or flashed.

Safe preparation commands (new output directories only):

```bash
umask 077
set +x  # Never trace credentials/tokens
ROOT=/Users/thanhhoa/Documents/Backend  # use the actual reviewed checkout on each host
PYTHON="$ROOT/.venv313/bin/python"
PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" manifest \
  --output /private/tmp/task7b-build-NEW_UNIQUE_ID
# On the actual Pi, AFTER approval to collect its read-only identity:
# "$PI_PYTHON" -B "$PI_ROOT/scripts/task7b_preflight.py" manifest \
#   --output /tmp/task7b-build-NEW_UNIQUE_ID --artifact "$APPROVED_PI_MODEL_PATH"
```

Record the new `source-manifest.sha256`, both Git HEADs/branches/status hashes and
local artifact hashes with every scenario. Compare source manifests on Backend,
Pi and Flutter build hosts. Record Python/Flutter/Dart/ESP-IDF/compiler/OS versions,
installed dependency versions and image digest if Docker is used. `requirements`
files do not pin the whole native/toolchain environment; Flutter's lockfile does
not pin the Flutter SDK. No clean rebuild or matching deployed build was certified.
Do not `git pull`, switch/reset branches, flash, calibrate or erase to obtain a
matching revision during preflight. Preserve dirty work and approve its artifact.

## 3. Prepared TEST database, catalog and terms

Prepared fixture: `/private/tmp/task7b-physical-fixture-ready-rkediltw`.
It contains only newly created TEST users (zero wallets), one test cabinet with
random device credentials and source-defined demo catalog/stock. Both flags were
false throughout. No legal document was registered. `private-credentials.json` and
`private-backend-env.sh` are mode 0600 inside a mode 0700 directory: do not publish,
commit or reuse their credentials. Temporary fixture files are not durable backups.

Regenerate rather than copying an unknown DB, using another new directory:

```bash
PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" prepare \
  --output /private/tmp/task7b-physical-NEW_UNIQUE_ID
TEST_SPACE=/private/tmp/task7b-physical-NEW_UNIQUE_ID
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
```

The helper never accepts a caller-supplied database URL. It creates a new absolute
SQLite file, applies base→0019, adds only TEST records and records a TEST SQLite
application ID, absolute path, device/inode, revision and unique cabinet UUID.
`check-db` opens read-only and checks all of these plus integrity/FKs. A replaced
file/restore requires a fresh reviewed identity; do not edit its marker to bypass
a failed check. No application is launched by `prepare`.

Use `baseline`, `full`, `partial`, `review`, `minimum`, and `consent` customers from
the private credential file. `zero` is reserved for automated fixture validation:
zero balance cannot normally pass the minimum unlock guard. Do not edit a live
wallet or lower the guard just to manufacture a zero-capture physical scenario.

Catalog in the prepared DB comes from `demo_products_for_cabinet()` through the
existing seeder, **only after creating the new disposable DB**. No general seed or
reset command is proposed for an existing store. Source currently gives all four
installed products 12,000 VND; physical stock is Milo×2, Pepsi×2, Pocky×1, Nabati×1.
A five-item basket Milo×2 + Pepsi×1 + Pocky×1 + Nabati×1 is therefore 60,000 VND and
**4 types · 5 items**. This is a TEST catalog, not proof of physical stock/prices.
Before every run, verify actual SKU, price, quantity, placement, model labels and
calibration against the isolated inventory. Pocky remains **54 ± 5 g**; no Sensor
Fusion/Tracker/calibration/firmware change is authorized.

The fixture text is [task7b-test-terms.txt](fixtures/task7b-test-terms.txt), explicitly
TEST ONLY / NOT LEGAL TERMS. UTF-8 exact bytes, LF, no BOM/CR/NUL, SHA-256 lower hex
are the existing `utf8-plain-text-v1` contract. TEST approval records are allowed
only in the identified disposable TEST registry, never in production configuration,
a production database, or a cabinet's persistent recovery store.

The test QR must address the new TEST cabinet, not `CAB-DEMO-001` or an old printed
production QR. The parser accepts a JSON cabinet-access payload. Safe preparation
of an image (no API call or registration-token creation):

```bash
"$PYTHON" -B - "$TEST_SPACE" <<'PYQR'
import json,pathlib,sys
import qrcode  # existing QR/Pillow dependency must be present; no automatic install
workspace=pathlib.Path(sys.argv[1])
marker=json.loads((workspace/'workspace.json').read_text())
payload=json.dumps({'type':'cabinet_access','cabinet_code':marker['cabinet_code']},separators=(',',':'))
qrcode.make(payload).save(workspace/'TEST-ONLY-unlock.png')
PYQR
```

Generating/scanning this image are separate actions: scanning can authorize/unlock
and is NOT allowed in preflight. Do not run the general QR generator against an
unidentified DB; its main command creates registration tokens.

### Future TEST consent workflow — blocked until separately approved

1. Publish the exact `test-terms.txt` bytes to an operator-controlled, trusted HTTPS
   **TEST-only** immutable URL (prefer a hash-addressed filename). No redirects,
   `text/plain; charset=utf-8`; the Backend and phone must both reach it. Do not use
   `curl -k`, disable certificate verification or mock fetches in physical testing.
2. Verify DB identity and hosted bytes; publish using the existing operator CLI
   while the debt flag is still OFF. Labels below are synthetic TEST metadata, not
   real legal approval. `TEST_TERMS_URL` must be supplied; none was invented here.

```bash
# FUTURE APPROVED TEST WRITES ONLY; not executed during this task.
source "$TEST_SPACE/private-backend-env.sh"
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
TEST_TERMS_VERSION=$(jq -r .terms_version "$TEST_SPACE/workspace.json")
TEST_TERMS_HASH=$(jq -r .terms_sha256 "$TEST_SPACE/workspace.json")
read -r -p 'Trusted immutable TEST-only terms HTTPS URL: ' TEST_TERMS_URL
curl --fail --silent --show-error --max-time 15 --proto '=https' \
  "$TEST_TERMS_URL" -o "$TEST_SPACE/hosted-test-terms.txt"
cmp "$TEST_SPACE/test-terms.txt" "$TEST_SPACE/hosted-test-terms.txt"
cd "$ROOT/backend"
"$PYTHON" -B -m app.cli.terms_documents --file "$TEST_SPACE/test-terms.txt" \
  --version "$TEST_TERMS_VERSION" --url "$TEST_TERMS_URL" --sha256 "$TEST_TERMS_HASH" \
  --approver 'TEST FIXTURE ONLY — no legal approval' \
  --approval-reference "TEST-ONLY-$(jq -r .test_id "$TEST_SPACE/workspace.json")" \
  --approval-timestamp "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" --expected-generation 0
```

If any document already exists, STOP: inspect current generation/history rather
than silently refreshing the expected generation or replacing content. Before
publication check the HTTPS response media type too; the Backend independently
rejects unsupported content. Its CLI compares file/hash/hosted content atomically.

3. In Flutter log in with a TEST customer, open Terms, read the displayed fixture,
   select the explicit checkbox and Accept. Capture version, loaded content/hash,
   URL and server acceptance timestamp from `GET /terms/acceptance` and `/terms/history`.
   Hash mismatch/stale/unapproved documents must disable/reject consent. Existing
   current consent remains valid through a later fetch outage. Login, Wallet,
   top-up and repayment remain available without consent.
4. Before real activation, replace this TEST workflow with genuine legal approval
   and a separate production registry. Never promote the TEST DB/approval records.

## 4. Future isolated startup and flag changes — NOT EXECUTED

Commands below assume Bash, Linux user systemd for scoped test units, an approved
LAN/VLAN accessible to phone/Pi, `curl`, `jq`, SQLite and existing SDKs/dependencies.
No systemd is assumed on this Mac; these host procedures are not validated against
actual deployed unit files. Use a reviewed equivalent if user systemd is unavailable.
Do not use Docker's migration-on-start entrypoint or existing production service
units for this fixture. A shell export is not inherited by an unrelated service.

### Backend, one process/instance, initial flag OFF

```bash
# AFTER explicit physical baseline approval and all applicable gates pass.
source "$TEST_SPACE/private-backend-env.sh"
TEST_ID=$(jq -r .test_id "$TEST_SPACE/workspace.json")
TEST_API_UNIT="svm-task7b-api-$TEST_ID-off"
TEST_BACKEND_PORT=19080
TEST_PROXY_PORT=19081
read -r -p 'Isolated Backend host IP/DNS reachable by test devices: ' TEST_HOST
TEST_ORIGIN="http://$TEST_HOST:$TEST_BACKEND_PORT"
TEST_API="$TEST_ORIGIN/api/v1"
mkdir -m 700 "$TEST_SPACE/evidence"
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
cat > "$TEST_SPACE/start-api.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
source "$1/private-backend-env.sh"
"$3" -B "$2/scripts/task7b_preflight.py" check-db --workspace "$1" > "$1/identity-before-start.json"
export DEBT_SETTLEMENT_ENABLED="$5"
export DEBT_PROCESSING_JOB_ENABLED=false
export AUTO_CREATE_TABLES=false REDIS_ENABLED=false
cd "$2/backend"
exec "$3" -B -m uvicorn main:app --host 0.0.0.0 --port "$4" --workers 1
SH
chmod 700 "$TEST_SPACE/start-api.sh"
systemd-run --user --unit="$TEST_API_UNIT" --property=Restart=no \
  /usr/bin/env bash "$TEST_SPACE/start-api.sh" "$TEST_SPACE" "$ROOT" "$PYTHON" "$TEST_BACKEND_PORT" false
systemctl --user status "$TEST_API_UNIT" --no-pager
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" verify-origin --origin "$TEST_ORIGIN"
curl -fsS "$TEST_API/terms/current" | tee "$TEST_SPACE/evidence/off-terms.json" | jq .
jq -e '.debt_settlement_enabled == false' "$TEST_SPACE/evidence/off-terms.json"
```

Verify `systemctl --user show "$TEST_API_UNIT" -p InvocationID -p ExecStart` points
to the exact test script/workspace/port; capture its invocation ID. Confirm the
process' filtered effective flags and absolute `DATABASE_URL` match the marker
without exposing credentials. `/health` alone is insufficient. The random test
device-key challenge must return the marker's exact cabinet UUID/code before any
mutating request. A wrong origin/identity is an immediate abort.

For a Linux-only process check, obtain MainPID and inspect only the required
nonsecret environment, never dump the whole environment:

```bash
PID=$(systemctl --user show "$TEST_API_UNIT" --property=MainPID --value)
python3 - "$PID" "$TEST_SPACE" <<'PY'
import json,pathlib,sys
pid=int(sys.argv[1]); workspace=pathlib.Path(sys.argv[2]).resolve()
marker=json.loads((workspace/'workspace.json').read_text())
env=dict(item.split(b'=',1) for item in pathlib.Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in item)
assert env[b'DATABASE_URL'].decode() == 'sqlite:///'+marker['database']
assert env[b'DEBT_PROCESSING_JOB_ENABLED'] == b'false'
print({key.decode():env[key].decode() for key in (b'AUTO_CREATE_TABLES',b'DEBT_SETTLEMENT_ENABLED',b'DEBT_PROCESSING_JOB_ENABLED')})
PY
```

### Future TEST debt enablement — separate physical approval required

After Task 7B.1 review and explicit physical approval, finish the OFF baseline,
finish/reconcile all sessions and secure the cabinet. Stop **only the identified
TEST API unit**, recheck DB and TEST consent, restart the same explicit wrapper
with final argument `true`. No persistent config or `.env` edit is needed:

```bash
# BLOCKED: separate remediation + activation + physical approval required.
systemctl --user stop "$TEST_API_UNIT"
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
TEST_API_UNIT="svm-task7b-api-$TEST_ID-on"  # distinct TEST unit; never overwrite the OFF unit
systemd-run --user --unit="$TEST_API_UNIT" --property=Restart=no \
  /usr/bin/env bash "$TEST_SPACE/start-api.sh" "$TEST_SPACE" "$ROOT" "$PYTHON" "$TEST_BACKEND_PORT" true
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" verify-origin --origin "$TEST_ORIGIN"
curl -fsS "$TEST_API/terms/current" > "$TEST_SPACE/evidence/on-terms.json"
jq -e '.debt_settlement_enabled == true and .approved_document != null' "$TEST_SPACE/evidence/on-terms.json"
# Repeat filtered process identity/flags verification above; scheduler must remain false.
```

The ON unit has a distinct name, so no transient unit's arguments are overwritten.
If that name already exists, STOP and inspect its invocation rather than replacing
it. Repeating an existing unit's start/restart preserves its original command and
flag. Capture actual ExecStart/process flags every time. The launch wrapper itself
rechecks database identity on every start/restart before opening the API.

### Pi / existing ESP32 / Flutter startup

**Hardware-affecting; future approval required.** First finish any existing real
session, secure the physical cabinet, take coordinated backups, preserve both old
Pi stores and stop its actual gateway service with approval. No second UART owner.
No flashing, power cycle, calibration, seed/reset or direct UNLOCK/LOCK command.

On the Pi create a new private TEST environment file (never overwrite its `.env`):
operator-supplied `PI_ROOT`, `PI_PYTHON`, actual model/shelf/UART/camera settings,
`BACKEND_BASE_URL=$TEST_ORIGIN`, marker's cabinet code and **test** device code/key,
and absolute `PI_QUEUE_DB_PATH=$PI_TEST_SPACE/durable.sqlite` and
`EVENT_LEDGER_DB_PATH=$PI_TEST_SPACE/durable.sqlite`. The two paths must resolve to
the same new test file for transactional Outbox. Keep this file for every restart;
never switch to an empty queue mid-test. Existing persistent stores stay untouched.
Set `CABINET_ID` to the marker's exact TEST cabinet UUID too, so an old optional ID
cannot leak from its `.env`. Copy only TEST device credentials securely to Pi;
never copy the Backend signing key, Backend env file, DB URL or customer passwords.
Do not put secrets in command lines/evidence.

```bash
# On Pi only; PI_TEST_PRIVATE_ENV has been separately reviewed and securely created.
PI_TEST_ID=THE_SAME_REVIEWED_TEST_ID
PI_TEST_UNIT="svm-task7b-pi-$PI_TEST_ID"
systemd-run --user --unit="$PI_TEST_UNIT" --property=Restart=no \
  /usr/bin/env bash -c 'set -euo pipefail; source "$1"; cd "$2/edge/pi_gateway"; exec "$3" -B app.py' \
  _ "$PI_TEST_PRIVATE_ENV" "$PI_ROOT" "$PI_PYTHON"
systemctl --user status "$PI_TEST_UNIT" --no-pager
journalctl --user -u "$PI_TEST_UNIT" -f -o cat
```

Actual startup must show current safe door/lock state, no old in-flight session,
current inventory/calibration, independent camera/weight readiness, matching device
cabinet, `DURABLE_COMMIT_MODE mode=transactional_outbox`, and no dead-letter/pending
commerce from another namespace. Initial stock in the test DB is not proof that
shelves are physically stocked. Do not run `merge_durable_store.py` in preflight.

On the phone build host, only after approved runtime/build review:

```bash
cd "$ROOT/mobile"
flutter devices
read -r -p 'Approved physical Flutter device ID: ' TEST_FLUTTER_DEVICE_ID
flutter run -d "$TEST_FLUTTER_DEVICE_ID" --dart-define="BASE_URL=$TEST_ORIGIN" \
  --dart-define=API_PREFIX=/api/v1
```

Use a dedicated test phone/profile. Existing secure storage can override the
compiled BASE_URL: explicitly set the Backend URL in the app's Backend connection
editor and verify the actual connected origin/test cabinet. Do not erase a real
user's secure storage. Confirm real auth, Wallet and realtime connection. Models,
calibration/ROI and deployed ESP32 provenance still need separate evidence.

## 5. Test account, requests and capture commands

Use a fresh case customer and a restricted scenario evidence directory per row.
No raw tokens, passwords or device keys go into the public evidence table. Session
IDs must come from the actual app/Backend, never a fabricated final payload.

```bash
# FUTURE TEST API writes after physical approval, in a shell with tracing OFF.
umask 077
CASE=baseline   # later full, partial, review, minimum, consent
CASE_DIR="$TEST_SPACE/evidence/$CASE"
mkdir -m 700 "$CASE_DIR"
jq --arg name "$CASE" '.cases[$name] | {email,password}' \
  "$TEST_SPACE/private-credentials.json" > "$TEST_SPACE/private-login-request.json"
curl -fsS "$TEST_API/auth/login" -H 'Content-Type: application/json' \
  --data-binary "@$TEST_SPACE/private-login-request.json" > "$TEST_SPACE/private-login-response.json"
chmod 600 "$TEST_SPACE/private-login-request.json" "$TEST_SPACE/private-login-response.json"
TEST_ACCESS_TOKEN=$(jq -r .access_token "$TEST_SPACE/private-login-response.json")
TEST_USER_ID=$(jq -r --arg name "$CASE" '.cases[$name].user_id' "$TEST_SPACE/private-credentials.json")
TEST_WALLET_ID=$(jq -r --arg name "$CASE" '.cases[$name].wallet_id' "$TEST_SPACE/private-credentials.json")
customer_get() { curl -fsS "$TEST_API/$1" -H "Authorization: Bearer $TEST_ACCESS_TOKEN"; }
customer_get debts/summary | tee "$CASE_DIR/summary-before.json" | jq .
customer_get "wallets/users/$TEST_USER_ID" > "$CASE_DIR/wallet-before.json"
# Per new intended credit only. On timeout reuse the SAME key/file, never regenerate.
read -r -p 'Whole VND TEST top-up: ' TEST_TOPUP_VND
TEST_TOPUP_KEY="TEST-$TEST_ID-$(python3 -c 'from uuid import uuid4; print(uuid4())')"
jq -n --arg amount "$TEST_TOPUP_VND" '{amount:$amount}' > "$CASE_DIR/topup-request.json"
printf '%s\n' "$TEST_TOPUP_KEY" > "$CASE_DIR/topup-key.txt"
submit_topup() { curl --fail-with-body --silent --show-error --max-time 30 \
  "$TEST_API/wallets/users/$TEST_USER_ID/topup" -H "Authorization: Bearer $TEST_ACCESS_TOKEN" \
  -H "Idempotency-Key: $TEST_TOPUP_KEY" -H 'Content-Type: application/json' \
  --data-binary "@$CASE_DIR/topup-request.json"; }
submit_topup > "$CASE_DIR/topup-first.json"
# Deliberate replay only when its scenario is approved:
# submit_topup > "$CASE_DIR/topup-replay.json"
```

Top-ups are internal/mock test credits, not real provider payment confirmation.
Preserve original request amount, user, key, request-body hash and transaction ID
across interruption/retries. Read current Wallet/debt state through GET after a
replay; an idempotent response may contain the original historical balance.

Before/after physical actions and after recovery, record a coherent DB snapshot:

```bash
read -r -p 'Observed actual session UUID (after real authorization): ' TEST_SESSION_ID
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" snapshot \
  --user-id "$TEST_USER_ID" --session-id "$TEST_SESSION_ID" --output "$CASE_DIR/backend-after.json"
customer_get "sessions/$TEST_SESSION_ID/lifecycle" > "$CASE_DIR/lifecycle.json"
customer_get "orders/by-session/$TEST_SESSION_ID" > "$CASE_DIR/order.json"
customer_get "wallets/$TEST_WALLET_ID/transactions?offset=0&limit=100" > "$CASE_DIR/ledger-api.json"
customer_get debts > "$CASE_DIR/debts.json"
customer_get debts/repayments > "$CASE_DIR/repayments.json"
curl -fsS "$TEST_API/sessions/$TEST_SESSION_ID/session-final" \
  -H "X-Device-Code: $TEST_DEVICE_CODE" -H "X-Device-Key: $TEST_DEVICE_KEY" > "$CASE_DIR/pi-ack-api.json"
curl -fsS "$TEST_API/device/inventory?include_weight_calibration=true" \
  -H "X-Device-Code: $TEST_DEVICE_CODE" -H "X-Device-Key: $TEST_DEVICE_KEY" > "$CASE_DIR/inventory-api.json"
```

Follow pagination until total is collected; the coherent TEST DB snapshot includes
all ledger/order/debt/allocation/inventory rows, not just page one. Missing order
on a review case is an expected 404, not a reason to synthesize one. Capture before
snapshots with another new output name (omit session flag before authorization).

Pi evidence commands, **read-only after future approval**, never instantiate a
store class to inspect it (constructors may initialize/recover data):

```bash
# On Pi, existing absolute TEST store; sqlite -readonly does not create a missing DB.
case "$TEST_SESSION_ID" in *[!a-fA-F0-9-]*|'') exit 1;; esac
sqlite3 -readonly -json "$PI_TEST_SPACE/durable.sqlite" \
  "SELECT event_id,session_id,status,sync_status,resolved_by_event_id FROM fusion_event_ledger WHERE session_id='$TEST_SESSION_ID' ORDER BY sequence_no;" \
  > "$PI_CASE_DIR/ledger-events.json"
sqlite3 -readonly -json "$PI_TEST_SPACE/durable.sqlite" \
  "SELECT event_id,session_id,item_type,idempotency_key,status,attempt_count,ack_status_code,ack_response_json FROM outbox_queue WHERE session_id='$TEST_SESSION_ID' ORDER BY id;" \
  > "$PI_CASE_DIR/outbox.json"
sqlite3 -readonly -json "$PI_TEST_SPACE/durable.sqlite" \
  "SELECT * FROM edge_checkout_state WHERE session_id='$TEST_SESSION_ID'; SELECT * FROM edge_session_final WHERE session_id='$TEST_SESSION_ID';" \
  > "$PI_CASE_DIR/checkout-state-and-final.txt"
sqlite3 -readonly -json "$PI_TEST_SPACE/durable.sqlite" \
  "SELECT * FROM session_vision_state WHERE session_id='$TEST_SESSION_ID'; SELECT * FROM delivery_commit_receipts WHERE event_id IN (SELECT event_id FROM outbox_queue WHERE session_id='$TEST_SESSION_ID');" \
  > "$PI_CASE_DIR/vision-and-commit-receipts.txt"
journalctl --user -u "$PI_TEST_UNIT" --since "$SCENARIO_START_UTC" -o short-iso-precise \
  > "$PI_CASE_DIR/pi.log"
# On Backend host:
journalctl --user -u "$TEST_API_UNIT" --since "$SCENARIO_START_UTC" -o short-iso-precise \
  > "$CASE_DIR/backend.log"
```

Evidence directories must be private. Sync their IDs/build hash and actual
observation times; do not alter Pi/ESP32/system clocks. Store screen recordings,
door/lock observations and redacted traces securely. Never export Outbox headers,
private credentials or whole process environments to the public bundle.

## 6. Physical scenario matrix and common acceptance rules — ALL NOT RUN

Before each scenario: verify identity/build/flags; record clock readings without
changing them; zero unintended pending commerce; real closed/locked baseline;
correct stock; current backend evidence and approved operator at cabinet. After
each: normal close, fresh locked/door proof, final/ACK/outbox reconciliation and
financial/inventory comparison. No next customer until the gate is safely ready.

| ID | Action and expected result | Abort / recovery |
| --- | --- | --- |
| P00 OFF known-good baseline FIRST | New `baseline` user, flags OFF, no debt, wallet 100k through ledger top-up; physical five-item 60k cart. Confirm pickups/returns and 4 types · 5 items. Close normally. One 60k purchase capture, wallet 40k, PAID/COMPLETED order; no debt/allocation; stock decremented by actual SKU quantities, one movement per sold SKU. Authoritative ACK COMPLETED only after reconciliation; Pi SESSION_READY only with independent closed/locked evidence. | Any mismatch/duplicate/unsafe door/lock → A1/A2 below. Do not proceed to debt scenarios if OFF baseline fails. Next wallet 40k is below unchanged default minimum 50k, so next unlock must fail for insufficient balance. |
| P01 consent | On isolated ON Backend after approval/remediation, an unaccepted test user with sufficient wallet cannot buy; primary TERMS_REQUIRED, legacy code TERMS_ACCEPTANCE_REQUIRED, all blockers included. Login/Wallet/top-up stay usable. Display/hash TEST text, explicit checkbox, record server evidence, then admission may pass. | Wrong URL/hash/version or invented approval → stop new consent, retain valid history, reload correct TEST metadata. Never bypass integrity/TLS. |
| P02 ON full payment | Fresh `full` customer, accepted TEST terms, wallet 100k/cart 60k → charged 60k, wallet 40k, total60k, original/remaining debt0, FULLY_PAID, payment paid, completed ACK and safe gate release. | Any false success/money/stock mismatch → A1. |
| P03 ON partial settlement | Fresh `partial`, accepted TEST terms, wallet50k/cart60k → charged50k, wallet0, one OPEN debt10k, order PARTIALLY_PAID, originalDebt10k/currentRemaining10k, SETTLED_WITH_DEBT. ACK COMPLETED means settled checkout, not fully paid. Safe Pi gate release does not wait for repayment. No full-order retry action. | No completed ACK without durable original charge + original debt = total, reconciliation and real lock/door proof. Otherwise A1/A2. |
| P04 debt blocks next QR | After P03, scan the test QR again. HTTP409 primary **UNPAID_ORDER_EXISTS**, blockers include OUTSTANDING_DEBT and insufficient balance (plus terms if missing). Debt10k/wallet0/minimum50k ⇒ required60k. No pending unlock/session or UART UNLOCK. | Any unauthorized physical unlock → immediate attended securing A2, suspend admission, preserve records. The old Task7A expectation of primary OUTSTANDING_DEBT is obsolete. |
| P05 top-up repayment/replay | Same debtor top-up50k with one preserved key: TOPUP50k + aggregate DEBT_REPAYMENT10k, one allocation, debtPAID/orderPAID, wallet40k. Original receipt remains charged50k/originalDebt10k; remaining0. Replay returns same original top-up/allocations; no second credit/debit. | If key lost or request result unknown, query/reconcile original request; never issue a new credit key speculatively. A1. |
| P06 regain eligibility / minimum | After P05, wallet40k < default50k still blocks. Another10k brings wallet50k, debt0/current consent valid ⇒ new QR may authorize. For debt10k/wallet0 with defaultminimum50k, first repay10k leaves required50k, then50k makes eligible. | Incorrect minimum/required amount or success based solely on required_topup=0 → A1. Do not silently change minimum to20k. The 10k+20k acceptance sequence belongs to isolated automated tests with an explicitly configured20k fixture. |
| P07 return | Pick and return one physical product while shopping; confirmed realtime cart quantity/type/total and shortfall clear accordingly, final charge/stock follow the final confirmed net basket only. | Lost/uncertain event, wrong shelf or reconciliation mismatch → review, no financial settlement. A1/A2. |
| P08 door-left-open | Under explicit supervised fault approval, hold open beyond normal 5s; no false physical-close/paid event. Observe actual configured warning/stuck-open behavior (defaults60s/180s); abort at warning unless approval explicitly permits reaching stuck-open. | Attended normal close if safe. STUCK_OPEN/abnormal evidence must stay gated/review; never claim locked from relay off. A2. |
| P09 lock-release failure / no-open | Use only a manufacturer/hardware-engineer-approved method (method not provided, hence NO-GO). Failure must not create a synthetic shopping session, door close, successful receipt or ready gate. Never-opening normal UNLOCK timeout is 5s in verified firmware source; physical behavior unmeasured. | Stop the attempt, keep public access blocked, qualified operator secures cabinet. Do not force relay/GPIO, obstruct a moving lock or repeatedly unlock. A2. |
| P10 REVIEW_REQUIRED | Use an approved safe uncertainty/door-safety scenario; do not handcraft SESSION_FINAL. Real unresolved evidence ⇒ REVIEW_REQUIRED/no successful ACK, no Order/charge/debt/inventory sale. Flutter shows verification required. | Safe normal close + preserve evidence. Do not patch states, forge final events or delete queue rows. Manual business resolution is outside this plan; A1/A2. |
| P11 Backend restart during finalization | Approved scoped restart (§7), after physical close/lock. Pi retains original interactions/final/outbox identity; Backend resumes/replays exactly once, no extra order/charge/debt/stock movement. REST/lifecycle recovers. | A1 if unsafe/timeout; restore SAME unit/DB/flags and wait/reconcile, not an old DB snapshot. |
| P12 Pi restart during checkout | Approved supervised restart (§7), only safe defined timing. Same durable TEST DB paths, original final identity; recover current session/final/ACK, safe gate release once; no duplicate financial effect. | Unknown/open/unstable lock means do not stop process/power as an improvised repair; A2. Never start with empty/replaced stores. |
| P13 lost final HTTP response | One approved matched completed response is lost only AFTER real Backend processing. Retry/recovered ACK uses original final_event_id/cart_version/interaction IDs; no duplicates. Pi releases gate only after recovered ACK and safe hardware. | Disarm proxy, retain namespace/keys, allow normal retry/recovery; A1 if inconsistent. |
| P14 interrupted top-up response | Approved matched top-up response lost after commit; resend identical user/body/key. Exactly one TOPUP and repayment allocation/debit; refreshed debt/order/wallet consistent. | Disarm and GET/replay original identity only; never create a new key for the uncertain operation. |
| P15 WebSocket disconnect/reconnect | Capture baseline versions, approved Backend restart/client reconnect (§7). Flutter must reconnect and REST-recover current receipt/cart/balance; older cart/lifecycle versions cannot overwrite newer state or show fully paid solely from ACK. | Restore same Backend, refresh current session/Wallet/debts; record missing events and recovered versions. A1 if UI/Backend diverge. |
| P16 controlled power loss | **Hardware method/lock power-loss behavior unverified: NO-GO.** Only an explicitly approved qualified operator may use a rated test power control at a separately approved safe boundary, with closed/locked cabinet, no moving actuator/customer, protected electronics. | A2; restore through the approved electrical procedure, then SAME stores and normal startup/recovery. No `reboot -f`, breaker/cord pulling, NVS erasure or guessed relay state. No exact power-switch command is invented for unknown hardware. |

For every scenario use the full evidence columns in §10 and the CSV template.
A safety/financial abort is **FAIL/ABORT**, not PASS after deleting/resetting state.

Restock only between fully reconciled sessions: operator physically restores the
verified stock and uses authenticated TEST admin refill API to add the same actual
positive quantities, preserving inventory audit. Never reseed/refill during a
session or reset financial data. The actual refill request requires SKU, product name, unit price, unit weight and
positive added quantity. Use exact isolated inventory values; do not invent prices
or overwrite calibration. Example for one operator-verified SKU, after obtaining a
TEST admin token in a private shell (never an actual production admin token):

```bash
# FUTURE APPROVED physical restock + TEST API write only, with no active session.
curl -fsS "$TEST_API/admin/cabinets/$TEST_CABINET_ID/inventory" \
  -H "Authorization: Bearer $TEST_ADMIN_TOKEN" > "$CASE_DIR/admin-inventory-before.json"
jq -e '.has_active_session == false' "$CASE_DIR/admin-inventory-before.json"
read -r -p 'Actual restocked SKU: ' REFILL_SKU
read -r -p 'Verified positive count physically added: ' REFILL_COUNT
jq --arg sku "$REFILL_SKU" --argjson count "$REFILL_COUNT" \
  '{items:[.items[]|select(.sku==$sku)|{sku,product_name,unit_price,unit_weight_grams,quantity_added:$count}],note:"TEST-only approved restock"}' \
  "$CASE_DIR/admin-inventory-before.json" > "$CASE_DIR/refill-request.json"
jq -e '.items|length == 1' "$CASE_DIR/refill-request.json"
curl --fail-with-body -sS "$TEST_API/admin/cabinets/$TEST_CABINET_ID/refill" \
  -H "Authorization: Bearer $TEST_ADMIN_TOKEN" -H 'Content-Type: application/json' \
  --data-binary "@$CASE_DIR/refill-request.json" > "$CASE_DIR/refill-result.json"
```

Capture the new inventory/refill log and physically close/secure before restarting
a case. If safe restock access is not available without manipulating session or
hardware state, STOP for a hardware-approved method; do not use mock-open or direct
UART commands as a maintenance bypass.

## 7. Exact future fault and recovery commands — explicit approval REQUIRED

All commands in this section are hardware/network-affecting and **NOT RUN**.
Authorize the specific scenario, unit, host, time/window and abort operator first.
No `pkill`, `kill -9`, real service restart, global firewall change or forced reboot.

### Scoped Backend/Pi restarts

```bash
# Verify the captured invocation/ExecStart/DB first. No production units here.
systemctl --user show "$TEST_API_UNIT" -p InvocationID -p ExecStart
systemctl --user restart "$TEST_API_UNIT"
# Recovery / verification after restart:
systemctl --user status "$TEST_API_UNIT" --no-pager
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" verify-origin --origin "$TEST_ORIGIN"
curl -fsS "$TEST_API/terms/current" | jq .
customer_get "sessions/$TEST_SESSION_ID/lifecycle" | jq .
# On Pi, after separately approved safe timing and same-store verification:
systemctl --user show "$PI_TEST_UNIT" -p InvocationID -p ExecStart
systemctl --user restart "$PI_TEST_UNIT"
# Recovery:
systemctl --user status "$PI_TEST_UNIT" --no-pager
journalctl --user -u "$PI_TEST_UNIT" -n 150 --no-pager
```

These are scoped service restarts, not proof of a forced power loss or a crash
at a specific transaction instruction. Observe the actual interruption boundary;
if shutdown waited for commit, record that rather than claim an interrupted DB
transaction. Do not escalate to SIGKILL/forced reboot without a separately approved
safety method.

Restart preserves the unit's explicit original flag and DB; it does not change
OFF→ON. If stopped rather than restarted, `systemctl --user start` restores the
same known TEST unit. A missing/unloaded unit requires recreating the reviewed
wrapper, not guessing a production service. Recheck pending/finalized session,
original outbox rows and real safe door/lock evidence before admitting anyone.

### Deliberately lost HTTP responses

`task7b_fault_proxy.py` is an **unstarted, TEST-only** relay. It validates fixture
identity locally and challenges the upstream test cabinet before startup and each
forward. Only a selected successful matching POST response can be consumed once.
It sends the real request unchanged and closes the client connection **after** the
Backend response; it never changes financial payloads or fabricates COMPLETED.
Review/awaiting/failure ACKs pass through. It has no network arm/control endpoint.
Only pure eligibility/guard functions were unit-tested; its live transport has
not been started/validated and must first be approved/rehearsed without hardware.

```bash
# FUTURE fault-network approval required. Backend host, dedicated supervised terminal.
"$PYTHON" -B "$ROOT/scripts/task7b_fault_proxy.py" --workspace "$TEST_SPACE" serve \
  --bind "$TEST_HOST" --port "$TEST_PROXY_PORT" --backend-port "$TEST_BACKEND_PORT" --execute-approved
# Before P13, test Pi must have been configured at quiescence to use this test proxy origin.
# Flutter/WS stay on the direct TEST_ORIGIN (proxy is HTTP only).
"$PYTHON" -B "$ROOT/scripts/task7b_fault_proxy.py" --workspace "$TEST_SPACE" arm \
  --kind final --target-id "$TEST_SESSION_ID" --execute-approved
# Recovery: disarm; proxy stays pass-through so Pi can retry the SAME original final.
"$PYTHON" -B "$ROOT/scripts/task7b_fault_proxy.py" --workspace "$TEST_SPACE" disarm
# Before P14, direct only this submit through the HTTP proxy using the exact original key/body.
"$PYTHON" -B "$ROOT/scripts/task7b_fault_proxy.py" --workspace "$TEST_SPACE" arm \
  --kind topup --target-id "$TEST_USER_ID" --idempotency-key "$TEST_TOPUP_KEY" --execute-approved
curl --fail-with-body --silent --show-error --max-time 30 \
  "http://$TEST_HOST:$TEST_PROXY_PORT/api/v1/wallets/users/$TEST_USER_ID/topup" \
  -H "Authorization: Bearer $TEST_ACCESS_TOKEN" -H "Idempotency-Key: $TEST_TOPUP_KEY" \
  -H 'Content-Type: application/json' --data-binary "@$CASE_DIR/topup-request.json"
# Expected transport failure is NOT proof of rollback. Inspect durable transaction first.
"$PYTHON" -B "$ROOT/scripts/task7b_fault_proxy.py" --workspace "$TEST_SPACE" disarm
submit_topup > "$CASE_DIR/topup-recovered.json"   # SAME key/body/customer, direct test Backend
```

Preserve `fault-evidence.ndjson` and response/request hashes with DB snapshots.
Before terminating a proxy the Pi relies on, disarm and let retries settle; do not
change Pi origin/restart it mid-actuator movement. Stop the supervised proxy with
Ctrl-C only after the cabinet is secure/no pending commerce; restore the reviewed
direct test origin between sessions. No permanent routing or firewall rule is used.

### WebSocket capture, disconnect and REST recovery

```bash
# FUTURE network/reconnection approval required. Auth handshake is sent in JSON,
# not a token-bearing URL. This client records frames; it does not replace Flutter evidence.
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" websocket \
  --origin "$TEST_ORIGIN" --session-id "$TEST_SESSION_ID" \
  --token-file "$TEST_SPACE/private-login-response.json" --output "$CASE_DIR/ws-frames.ndjson" \
  --cycles 3 --seconds 30 --execute-approved
# Separately approved restart in another terminal triggers disconnect, then normal reconnect.
systemctl --user restart "$TEST_API_UNIT"
# Recovery commands:
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" verify-origin --origin "$TEST_ORIGIN"
customer_get "sessions/$TEST_SESSION_ID/lifecycle" > "$CASE_DIR/rest-recovered-lifecycle.json"
customer_get debts/summary > "$CASE_DIR/rest-recovered-debt-summary.json"
```

Capture cart `cart_version`, lifecycle `lifecycle_version`, balance/session payloads,
receive times, disconnect/reconnect and recovered REST values. Flutter's actual
reconnect and rendered receipt/debt banner must be observed on the test phone,
including stale-version rejection; a separate Python client alone cannot prove it.
Do not disable the Pi management network or a phone's radio/clock without another
explicit device-specific plan and recovery channel.

## 8. Abort, securing and emergency disable

**A1 financial/protocol abort:** any second order/capture/debt/allocation for the
same intent, wrong ownership/DB, negative/nonintegral VND, wrong SKU quantity/stock,
original charged+original debt≠total, changed original evidence after repayment,
REVIEW_REQUIRED with financial changes, success without Backend proof, stale UI
success, dead-letter commerce or unsafe ACK → stop all further customer actions,
record evidence, disarm fault rules, preserve services/stores needed for recovery,
and suspend admission. Do not refund/retry a full debt-backed order, invent final
payloads, manually delete/mark sent events, cancel orders or edit ledger/debts.
Only a separately reviewed reconciliation/remediation may resolve uncertainty.

**A2 hardware abort:** door state unknown/open unexpectedly, no fresh lock proof,
stuck-open warning, release failure, actuator error, inconsistent shelf readiness,
power/temperature/electrical risk or unplanned process restart → keep customers
away, station the trained operator, stop new scans/admission, close normally only
if physically safe and wait for actual independent lock/door feedback. Relay OFF,
STATUS or a software ACK is not a substitute for the physical close boundary.
Do not force a door/lock or issue debug UART unlock/lock, fabricate GPIO evidence,
disable safety checks, tare/recalibrate/flash/erase, or repeatedly cycle power.

If closed/locked state cannot be verified, retain supervision and use the cabinet
manufacturer/hardware lead's approved mechanical/electrical securing procedure.
That procedure and lock power-loss fail mode are **not supplied/verified here**;
this is a physical-execution blocker, not permission to invent an emergency method.
Keep Pi running to finish a safe in-flight close when appropriate; never interrupt
a moving lock merely to satisfy a software checklist.

Emergency admission suspension/feature-disable on the **identified TEST deployment**:

```bash
# First secure/attend cabinet and preserve the in-flight recovery context.
# On Backend host: stop admission by stopping only the identified TEST API unit.
systemctl --user stop "$TEST_API_UNIT"
# On Pi ONLY after safe quiescence/secure close, preserve its journals then:
systemctl --user stop "$PI_TEST_UNIT"
# Scheduler was never installed/enabled for TEST; inspect actual host units read-only:
systemctl is-active smart-vending-debt-processing.timer
systemctl is-active smart-vending-debt-processing.service
```

Stopping admission/keeping the cabinet attended is the immediate hardware safety
action. With the reviewed **Task 7B.1 artifact**, setting the creation flag false
preserves existing-debt purchase blocking and automatic collection through top-up.
It is not a hardware emergency stop: debt-free full-payment shopping still works.
Do not deploy an older artifact that skips OFF-mode enforcement/collection, or
restore a database snapshot to erase debt. Database read failures must reject
admission rather than treating debt as zero; collection failure rolls back the
whole top-up. Keep the TEST API stopped until the identified deployment, database,
current sessions and cabinet securing state are verified under the approved
recovery procedure. This task performs no restarts or flag changes.

When no outstanding debt/pending financial outcome exists and a supervised OFF
restart is approved, recreate the reviewed wrapper with final argument `false`,
verify actual process DB/flags/identity again, and run debt-free baseline before
resuming anything. Never restore old databases to erase outstanding debt.

## 9. Reminder/write-off scope and consistent backup/restore

Long-duration reminders/write-off are **excluded from physical E2E**. Keep the job
flag false and timer inactive. Use existing isolated tests with injected `now`
(e.g. `backend/tests/test_debt_processing.py`) for complete24h milestones1/3/7 and
write-off30days, with preserved written_off_at/collectibility. Never change device
clocks, production timestamps or edit real debt due/write-off dates. Clock drift
is observed/documented, not fixed by time manipulation during a scenario.

### Coordinated maintenance boundary — future explicit approval only

Stop new admission, finish/reconcile sessions, verify physically closed/locked
and no moving actuator, capture IDs/ACK/pending queues. Then approved Pi gateway
and scheduler writers stop; wait for Backend in-flight writes and stop its writers.
Identify **all distinct** SQLite stores or the PostgreSQL source and actual service
units/absolute paths. Pi ledger/outbox may share a DB: back it up once as one unit.
If split, quiesce both and preserve both, all checkout/vision/final/commit-receipt
rows and the active-session recovery context. Preserve existing private config
separately with restricted access. Do not copy only the main live WAL file or
migrate/merge journals as a backup operation.

Record stopped service/instance evidence and a common recovery boundary; independent
DB snapshots alone are not a distributed transaction snapshot. No active customer
or unacknowledged post-backup intent may be silently discarded by a restore.

### SQLite `.backup`, integrity check and temporary restore

```bash
# FUTURE MAINTENANCE / service-affecting commands, NOT executed on persistent stores here.
# ACTUAL_* unit names must be inspected/approved, never guessed from templates.
sudo systemctl stop "$ACTUAL_PI_GATEWAY_UNIT"    # on Pi, only after securing/quiescence
sudo systemctl stop "$ACTUAL_SCHEDULER_TIMER"    # on scheduler host, if installed
sudo systemctl stop "$ACTUAL_SCHEDULER_UNIT"
sudo systemctl stop "$ACTUAL_BACKEND_UNIT"       # or reviewed container writer stop
# Run per DISTINCT approved SQLite source; absolute paths without quotes/newlines.
umask 077
BACKUP_DIR=$(mktemp -d /tmp/task7b-backup-XXXXXXXX)
SQLITE_BACKUP="$BACKUP_DIR/snapshot.sqlite"
SQLITE_RESTORE="$BACKUP_DIR/restore-check.sqlite"
test -f "$SOURCE_SQLITE" && test ! -e "$SQLITE_BACKUP" && test ! -e "$SQLITE_RESTORE"
sqlite3 -readonly "$SOURCE_SQLITE" ".backup '$SQLITE_BACKUP'"
sqlite3 -readonly "$SQLITE_BACKUP" 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
sqlite3 "$SQLITE_RESTORE" ".restore '$SQLITE_BACKUP'"
sqlite3 -readonly "$SQLITE_RESTORE" 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
# Expected exactly 'ok' plus no FK rows, not just an exit code.
sha256sum "$SQLITE_BACKUP" "$SQLITE_RESTORE"  # or shasum -a 256 on macOS
```

Verify logical schema/table rows, financial reconciliation, migration revision,
Pi finals/outbox/ACK/checkout/vision state and latest request identities on the
**temporary restored copy**. Backups/restores can have different file bytes: row
and invariant equality matter, not a requirement that two DB file hashes coincide.
No server/Pi should be started against the restored copy during preflight. Do not
restore over source/active stores; keep snapshots encrypted/off-host with an
approved retention/RPO/RTO policy. A restore procedure must include credentials,
permissions and application version, not just DB file existence.

### PostgreSQL consistent snapshot and separate temporary restore

Use reviewed libpq service files for credentials; source and restore server
identities must be independently verified. `pg_dump` uses one consistent MVCC
snapshot; serializable-deferrable can wait for a safe snapshot. For the coordinated
physical boundary keep application writers quiesced as above. Compatible PG tools,
roles, grants/extensions and server configuration need DBA review.

```bash
# FUTURE AUTHORIZED DB BACKUP; never point restore at an existing database.
PGSERVICE="$BACKUP_PG_SERVICE" psql -X -v ON_ERROR_STOP=1 \
  -c 'SELECT current_database(),current_user,inet_server_addr(),inet_server_port();'
PGSERVICE="$RESTORE_PG_SERVICE" psql -X -v ON_ERROR_STOP=1 \
  -c 'SELECT current_database(),current_user,inet_server_addr(),inet_server_port();'
PGSERVICE="$BACKUP_PG_SERVICE" pg_dump --format=custom --serializable-deferrable \
  --file="$BACKUP_DIR/backend.dump"
pg_restore --list "$BACKUP_DIR/backend.dump" > "$BACKUP_DIR/contents.txt"
RESTORE_DB="task7b_restore_$(python3 -c 'from uuid import uuid4; print(uuid4().hex)')"
PGSERVICE="$RESTORE_PG_SERVICE" createdb "$RESTORE_DB"  # refuses an existing name
pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
  --dbname="service=$RESTORE_PG_SERVICE dbname=$RESTORE_DB" "$BACKUP_DIR/backend.dump"
psql "service=$RESTORE_PG_SERVICE dbname=$RESTORE_DB" -X -v ON_ERROR_STOP=1 \
  -c 'SELECT current_database(); SELECT version_num FROM alembic_version;'
```

Compare row/invariant snapshots and append-only financial/consent evidence on the
new restore. `--no-owner --no-acl` is for the disposable verification environment;
it is not proof that a real recovery's ownership/grants are correct. Do not apply
migrations/downgrades, delete debts or use `pg_restore --clean` against the source.
Pi journals and Backend must be reconciled before any later approved resumption.

### Rehearsal actually performed here

The dedicated helper can repeat the procedures only with a checked disposable
workspace and a **new** private output/PG cluster. It never accepts a persistent
DB URL or starts the application/physical hardware:

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  "$PYTHON" -B "$ROOT/scripts/task7b_backup_rehearsal.py" \
  --workspace /private/tmp/task7b-physical-fixture-ready-rkediltw \
  --output /private/tmp/task7b-backup-NEW_UNIQUE_ID --postgres
```

Results and exact evidence paths are recorded in §11 after validation. These
rehearsals prove the tooling on new TEST stores, not restorability of unknown real
Pi/production DBs, permissions, keys, or hardware recovery states.

## 10. Required evidence for EVERY physical scenario

Use [task7b-physical-evidence.csv](task7b-physical-evidence.csv), one row per scenario
and phase (before/action/after/recovery). All actual physical results start **NOT
RUN**. Never fill PASS from expected values or automated test results.

| Evidence field | Required content |
| --- | --- |
| Test / source / session | Scenario ID, test workspace UUID, source SHA-256, Backend/Pi/Flutter/ESP32/model identity, actual session UUID or N/A with reason, operator/time. |
| Wallet / ledger | Wallet before/after, all relevant TOPUP/PURCHASE/DEBT_REPAYMENT records with UUID/key/type/amount/balance-before/after; request body digest and stable retry key. |
| Order / debt / repayments | Order/payment status/total, original charge/debt vs current remaining, debt ID/status/written_off_at, repayment allocation UUIDs/amounts; uniqueness counts before/after/retry. |
| Receipt / lifecycle | REST receipt fields total/charged/debt_original/debt_remaining/debt_id/payment_status/settlement_state/wallet_balance_after, lifecycle status/version and failures; separate settlement ACK from full payment. |
| WebSocket | Authenticated session association (no token), raw received payloads and cart/lifecycle versions, balance updates, receive timestamps, disconnect/reconnect and REST recovery; Flutter screen evidence. |
| Pi final / ACK / Outbox | Immutable final_event_id/cart_version/interactions, Outbox event/idempotency/status/attempts/ACK payload, recovery state/final/commit receipts; no pending/dead-letter commerce hidden. |
| Inventory | SKU/quantity before, confirmed pickup/return, expected net final stock and actual after; sale/refill movement IDs; shelf placement/calibration. |
| Door / lock | Initial/current physical observations, fresh DOOR opened/closed and LOCK status/close boundary, warning/abnormal/final lock evidence, gate release/SESSION_READY only when safe. Video/log timestamps and operator observations. |
| Verdict | Expected outcome, observed actual outcome, PASS/FAIL/ABORT/NOT RUN, abort/recovery steps, unresolved discrepancies and reviewer sign-off. |

Financial consistency acceptance: for every settled order, original purchase
capture + original debt = total; repayment allocations = DEBT_REPAYMENT debits;
remaining debt = original minus allocations; wallet equals complete ledger; no
negative balance; each intent/order/final appears once; inventory delta equals
confirmed net items. REVIEW_REQUIRED has no financial/inventory sale effects.
Never use `ack_state=COMPLETED` alone to assert payment PAID. Retain before/after
and duplicate-recovery evidence, including legitimate historical receipt values.

## 11. Current audit results and source inventory

Completed preparation evidence:

| Check | Actual result |
| --- | --- |
| Preparation-tool unit checks | **10 passed**, including new DB/identity protection, deterministic dirty/untracked source manifest, OFF-mode NO-GO probe, read-only owner-scoped snapshots and pure response-loss predicates. No fault proxy/server was started. |
| Shell/Python validation | Python AST checks passed; all **20 Bash blocks** parsed with `bash -n` only (no execution). |
| Source entries | **618**, including relevant dirty/untracked root and firmware source. |
| Source SHA-256 | `c6c8a5272a0f75f8b439f88c908132b5078d4879d87621dfa78e8dc58d9f0eda` |
| Local Pi source subset SHA-256 | `cbb2d06ca8e56fc3c8dbce11159576377845a2a6d0a1214fa43735889d3c8ada` (68 entries; not an attestation of the actual Pi). |
| Working tree | Root and firmware both dirty. Root tracked diff statistics at capture: **77 files, 1,898 insertions, 548 deletions**; untracked source is separately included in the manifest, not omitted because `git diff --stat` ignores it. |
| SQLite backup/temporary restore | **PASS**, matching logical snapshots across all **33 tables**, integrity `ok`, no FK failures. Only the newly prepared TEST source was used. |
| PostgreSQL backup/temporary restore | **PASS**, new socket-only PostgreSQL cluster, complete migration chain, TEST top-up fixture, consistent `pg_dump --serializable-deferrable`, isolated restore and matching logical snapshots across **33 tables**. Private server stopped successfully. Roles/grants/real-store recovery not certified. |
| TEST terms | Prepared bytes SHA-256 `dfd9cba7a5815c2e945f6bf1162fc5bc954dce48175480fad92663ebfb2fb1c4`; no registry approval or consent was created. TEST QR image prepared privately; never scanned. |
| Debt rollback audit | **NO-GO**, exit2 expected: persistence/query access confirmed; OFF top-up50k left debt10k/allocation0/wallet50k. Normal unpaid blocker still works; independent debt guard is missing. |
| Physical / fault / activation | **NOT RUN**. No full Backend/Pi/Flutter regressions rerun in this preparation-only task; their unchanged runtime baseline is cited above, not counted as new physical evidence. |

Published nonsecret evidence: [source manifest](task7b-preflight-evidence/source-manifest.json),
[manifest digest](task7b-preflight-evidence/source-manifest.sha256),
[build metadata](task7b-preflight-evidence/build-metadata.json),
[Pi subset](task7b-preflight-evidence/pi-source-manifest.json),
[rollback finding](task7b-preflight-evidence/rollback-findings.json), and
[backup results](task7b-preflight-evidence/backup-restore-results.json).
The full root/firmware status and diff-stat snapshots are retained privately in
`/private/tmp/task7b-build-evidence-rkediltw/`; they contain filenames/statistics,
not raw secret content or database/log/build file contents. Capture preceded the
addition of this non-runtime public evidence packet; the canonical source ID is
unchanged by documentation/evidence updates.

Local candidate binaries (NOT proof of flashed firmware):

| Artifact | SHA-256 |
| --- | --- |
| `firmware/esp32_node_1/build/esp32_node.bin` | `cb1717bdd50f0a3ef77d695199ca9a9ae4869a3c875231021ab6cd919ce7b9f0` |
| `firmware/esp32_node_1/build/esp32_node.elf` | `a1a7cba90911eeae73297800e6a059400319214eca8cb8c6fe69efb6879dc025` |
| `firmware/esp32_node_1/build_macos/esp32_node.bin` | `99212da4965fe4a1e271e9509c30b0994a4504cc7f2042c3e3b29bbc082b2978` |
| `firmware/esp32_node_1/build_macos/esp32_node.elf` | `0956e57c20335249556680651db477a069b2850bfc7e379d92bb33cfa04f8c46` |

The two candidate BIN hashes differ. No choice is silently treated as the installed
image. No model or Flutter package was found in the searched local candidate
locations; external/deployed model and actual app build remain unverified.
Actual Pi/model/shelf-profile checksums and the physical flashed-image provenance
must be collected before execution approval. Do not infer them from a desktop
checkout or stale build directory.

Private preparation/rehearsal artifacts retained for review:

- `/private/tmp/task7b-preflight-rkediltw/`: preservation snapshot, final preparation
  test log and parsed shell blocks.
- `/private/tmp/task7b-physical-fixture-ready-rkediltw/`: fresh TEST DB, identity,
  private credentials/env, exact TEST text and TEST-only QR. Both flags false.
- `/private/tmp/task7b-rollback-audit-rkediltw/`: separate disposable OFF-mode
  financial probe and detailed findings.
- `/private/tmp/task7b-backup-check-rkediltw/`: SQLite copies, PG dump/restore logs
  and results; private PG server stopped.

Final source-manifest repetition produced byte-identical content and the same
SHA-256. All **15 additions** are preparation documents/tools/evidence only; **zero
pre-existing files changed**, no files were removed, and Git HEAD/firmware status
match the starting snapshot. The evidence CSV contains **68 NOT RUN rows** covering
all17 scenarios and before/action/after/recovery phases.

All pre-existing application, Pi/Flutter/firmware files, persistent DBs,
configuration and Git HEAD are preserved. New files only:

- `scripts/task7b_preflight.py` (manifest/new TEST DB/identity/OFF audit).
- `scripts/task7b_capture.py` (read-only TEST snapshots; future approved WS capture).
- `scripts/task7b_fault_proxy.py` (unstarted future approved one-shot loss relay).
- `scripts/task7b_backup_rehearsal.py` (new TEST-only backup/restore rehearsal).
- `scripts/tests/test_task7b_preflight.py` (10 offline/preparation checks).
- This report, TEST text, physical evidence CSV, and nonsecret evidence packet.

**Stop for review.** Task 7B.1 implementation approval does not authorize physical
execution. Review the repair and updated source/build identity, TEST HTTPS workflow,
real hardware securing/power/release methods, actual-store backup boundary and
specific physical/fault scenarios. Real legal activation remains independently
blocked. No approval is inferred from these commands, expected results or tests.


## Task 7B.1 rollback-safety repair

Scope: approved software implementation and disposable automated validation only.
No live flag, minimum balance, scheduler, persistent store or cabinet was changed.
The scheduler and debt-creation defaults remain false; the existing minimum
balance default remains **50,000 VND**, configurable with
`MIN_WALLET_BALANCE_TO_UNLOCK`. The 12,000 VND setting below is test-only.

### Current behavior and transaction proof

- `DEBT_SETTLEMENT_ENABLED=false` disables creation of new checkout debts. Existing
  positive OPEN, PARTIALLY_PAID and WRITTEN_OFF balances remain purchase blockers
  and are collected by subsequent top-ups. Terms onboarding remains conditional
  on the existing feature policy; login/wallet/repayment access remains available.
- The shared admission policy retains priority UNPAID_ORDER_EXISTS →
  OUTSTANDING_DEBT → INSUFFICIENT_BALANCE_TO_UNLOCK → TERMS_REQUIRED. All blockers,
  terms_required and financial amounts remain in the existing structured response.
  Pending-unlock polling still acquires the common guard locks and cancels stale
  ineligible authorization before returning it to Pi. Database errors propagate;
  they are never converted into zero debt or a successful authorization.
- Under the existing wallet lock, a new top-up reads and validates collectible
  debt and freezes its FIFO allocation plan **before** credit. The TOPUP credit,
  aggregate DEBT_REPAYMENT debit, immutable allocations, updated debt/order state,
  reconciled wallet balance and completed HTTP idempotency response remain one
  transaction. There are no new internal commits. Broadcasts follow commit.
- New debt-aware TOPUP metadata records `debt_repayment_enabled=true`, the actual
  creation flag value and `debt_allocations`. Repayment/receipt proof accepts this
  marker or the original historical `debt_settlement_enabled=true` marker. The
  receipt still requires matching durable ledger/allocation totals, ownership,
  currency, balances, original settlement amounts and physical evidence. This is
  an additive internal JSON marker, without migration or response-shape changes.
- Existing committed top-ups return their original transaction/response before
  any new planning. Old OFF-mode credits are never retroactively collected on
  retry, even after new debt appears or the creation flag changes. Repeated
  repayment of a debt-aware credit uses its original debit/allocation identity.
- No-debt OFF top-ups retain their legacy metadata and optional internal key;
  debt-bearing credits require a stable key. The full-payment checkout path,
  payment retry protections and Pi production code are unchanged.
- Flutter no longer treats creation OFF as permission to hide an existing debt
  restriction. Debt dashboards, error cards and required top-up amounts use the
  Backend minimum, without an assumed unlock threshold. The 50k top-up preset is
  a suggested amount, not an unlock minimum. Tests cover a 12,000 VND minimum,
  11,999 rejection, 12,000 acceptance, debt10k/wallet0 → required22k, repayment-only
  top-up10k → required12k, and funding to the exact boundary.

### Files changed in this task

Runtime: `backend/app/services/purchase_eligibility.py`,
`backend/app/services/wallet_service.py`, `backend/app/services/debt_service.py`,
`backend/app/services/settlement_receipt_service.py`,
`mobile/lib/features/debt/presentation/providers/debt_provider.dart`,
`mobile/lib/features/debt/presentation/widgets/debt_summary_card.dart`.

Tests: `backend/tests/test_debt_repayment.py`,
`backend/tests/test_wallet_balance_guard.py`, new
`backend/tests/test_debt_rollback_safety.py`,
`mobile/test/debt_management_test.dart`, `mobile/test/debt_topup_test.dart`,
`mobile/test/helpers/debt_fakes.dart`.

Preflight: `scripts/task7b_preflight.py`,
`scripts/tests/test_task7b_preflight.py`, and this document. The probe now asserts
OFF-mode collection and independent debt blocking; exit0 is an automated rollback
check only. Historical source manifests and unsafe-probe output remain unchanged.

### Automated evidence

Final full run: `/private/tmp/debt-validation-l2n50bn1/`.

| Check | Actual result |
| --- | --- |
| Full Backend/Pi regression | **1,320 passed, 1 skipped, 0 failed**, 149.05 seconds. Skip: opt-in timed host benchmark. 32 dependency deprecation warnings (WebSocket legacy API / Python SQLite datetime adapter). |
| New rollback-safety module | **19 passed**, including PostgreSQL and SQLite top-up/unlock serialization, real ON→OFF settlement/repayment, WRITTEN_OFF audit, restarts/replays, database-read failures and 12k boundaries. Included in the full total. |
| Debt repayment regression | **71 passed**, including both flag modes, FIFO, four rollback stages, HTTP/service duplicate keys and concurrent top-ups. PostgreSQL concurrency runs both flag values; its crash/restart/WRITTEN_OFF recovery also runs with creation OFF. Included in the full total. |
| PostgreSQL fresh bootstrap | **PASS**, base through `20261017_0019`, no skipped revisions. Private socket-only PostgreSQL 17 cluster; stopped cleanly in runner cleanup. |
| SQLite/PostgreSQL migrations | All existing migration regression tests passed, including **44 historical-migration repair cases**. No migration/schema files changed. Included in the full total. |
| Live Flutter/Backend/Pi harness | **PASS** through `test_debt_flutter_e2e.py`, using its new disposable database/loopback server and unchanged Pi gate implementation. This is software integration, not hardware execution. |
| Flutter analyze | **PASS**, no issues. |
| Standalone Flutter regression | **103 passed, 1 skipped, 0 failed**. Skip: live Backend harness without its injected URL; that case passed separately inside the Backend suite above. |
| Preflight tool tests | **10 passed**, `python -B -m unittest scripts.tests.test_task7b_preflight -q`; fresh TEST stores only, no physical servers/fault proxy. |
| Whitespace / preservation | Changed-file `git diff --check` passed. Compared initial SHA-256 hashes: only the fourteen listed existing files changed, plus the one new rollback test module. Other source changes, configuration, persistent database files, migration files and Pi source were preserved; HEAD and firmware status are unchanged. |

Reproduce the full isolated run (creates new disposable stores, no existing server):

```bash
PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 \
  .venv313/bin/python -B scripts/validate_debt_management.py --postgres --flutter
.venv313/bin/python -B -m unittest scripts.tests.test_task7b_preflight -q
```

New source attestation: `/private/tmp/task7b-build-7b1-417460ea60/`,
619 relevant source files, SHA-256
`e2e7c42df517c6f991e6c7fa3d5dc016449edf296713e695ec65e56681de7a58`.
Branch remains `feat/wallet-balance-guard-realtime`, HEAD
`b2930c2d16a483f1fe10f0885e6c65e74c85c56f`. Root and firmware trees remain dirty;
HEAD alone cannot reproduce this build. Secrets, `.env`, databases, logs and
generated files are excluded from source identity. Firmware/model candidate
hashes do not certify what is deployed; on-device evidence is still required.
The original public preflight evidence packet was not overwritten.

### Remaining physical and activation gates

**NO-GO for physical execution or activation until separately approved.**
Re-attest/review the dirty working-tree artifact and actual Pi/model/ESP32 build
identity; isolate the Backend/database/device credentials/Pi stores/test cabinet;
host the labeled TEST document at a trusted immutable HTTPS URL and approve only
that isolated TEST workflow. Verify actual service identities, consistent backup
boundaries, safe cabinet securing/power/lock procedures and the debt-free OFF
physical baseline before any debt scenario. Restart/fault scenarios need their
own explicit approval. No per-user/cabinet feature canary was added, and realtime
fan-out still requires one Backend process/instance. Real activation additionally
requires final legal content, approver identity/reference/time, immutable URL,
verified SHA-256 and version. No physical evidence rows were marked PASS here.

## Task 7B.2 readiness closure — no physical execution

This section is the current preparation assessment. It supersedes the older
workspace paths and pending-remediation gates above; the original evidence remains
historical. **No Backend/Pi/Flutter runtime service was launched, cabinet operated,
fault injected, scheduler activated, or debt creation enabled in Task 7B.2.**
Only new disposable stores and preparation/backup checks were used. The existing
tool tests exercise an in-process TEST API client; no network API server or
hardware application was launched.

### Applicable GO / NO-GO gates

| Gate | Verified here | Remaining requirement / scope |
| --- | --- | --- |
| Reviewed source | All **619** entries, exact bytes and executable bits, still match Task 7B.1 SHA-256 `e2e7c42df517c6f991e6c7fa3d5dc016449edf296713e695ec65e56681de7a58`. HEAD/branch unchanged; trees remain dirty. Portable reference published below. | Approve this complete working-tree artifact; HEAD alone is insufficient. |
| Software compatibility | Validated Task 7B.1 baseline: Backend/Pi **1,320 passed, 1 skipped**; Flutter **103 passed, 1 skipped**, analyze clean. ACK/receipt, versioned WS/REST, rollback collection, current consent and 12k boundaries covered. No runtime source changed here. | Actual deployed Backend/Pi/phone/model/ESP32 identities are **UNVERIFIED**. Blocks first physical test. |
| Isolated stores/accounts | Two fresh TEST databases at base→0019, random independent signing/device credentials, TEST customers/wallets/inventory; both flags OFF, wallets zero, terms registry empty. | Exclusive Pi/phone routing, dedicated test network/hosts, service identity and egress policy remain **UNVERIFIED**. Blocks first physical test. |
| Minimum / scheduler | Local current configuration read-only snapshot: **50,000 VND**. Frozen only in new baseline TEST env; separate optional TEST profile **12,000 VND**. Scheduler OFF in both. | Verify actual isolated process/REST minimum against its profile; never alter the live setting. |
| TEST terms | Exact 998-byte fixture, hash-addressed content bundles prepared in both workspaces. No document registered and no legal approval invented. | Trusted TEST HTTPS host/certificate/reachability not supplied; publication and Flutter consent remain **NO-GO for ON scenarios**. Not a prerequisite for the debt-free OFF baseline. |
| Hardware/operator | Source uses relay GPIO4 HIGH→UNLOCK / LOW→LOCK; MC-38 GPIO5 pull-up, LOW→closed. These are source semantics, not measured wiring. | Qualified operator, relay polarity/ratings, lock power-loss behavior, independent securing method, MC-38 wiring/physical agreement, ESP32/model provenance and safe restart procedures require signoff. Blocks first physical test. |
| Backups | Fresh Backend SQLite and PostgreSQL restore rehearsals passed, all 33 tables logically equal; private PG stopped. Fresh nonempty Pi six-table fixture restored identically, including pending Outbox/final/checkout/vision evidence. | Actual store paths, coordinated quiescent snapshot boundary, off-host retention/RPO/RTO, restore ownership/grants and responsible operator remain unverified. Blocks first physical test. |
| Authorization | Preparation only. | Separate explicit approval for P00 and each later physical/fault stage. No startup/scan/top-up/activation command below has been executed. |
| Real deployment | No real legal evidence supplied. | **NO-GO for real activation** until approved content, approver/reference/time, immutable URL, SHA-256/version and renewed existing-user consent are verified. Never promote a TEST DB/approval. |

There is no per-user/per-cabinet debt canary. The flag is process-global; one
Backend process/instance is required by current in-process WebSocket fan-out.
Use a dedicated Backend+database, device credentials, phone/profile and isolated
Pi stores/test cabinet. Do not attach the production Pi service and TEST service
to the same UART/cameras concurrently. An OFF flag preserves existing-debt guards
and collection; it is not an admission kill switch or a hardware emergency stop.

### Prepared artifacts and identity commands

Baseline workspace: `/private/tmp/task7b-ready-baseline-f31f1128f6`.
Optional 12k workspace: `/private/tmp/task7b-ready-optional-12000-f31f1128f6`.
Each contains `workspace.json`, `readiness-profile.json`, mode-0600 private TEST
env/credentials, isolated SQLite database, exact TEST text, unscanned
`TEST-ONLY-unlock.png` and a **prepared,
not executed** `start-api-reviewed.sh`. The wrapper verifies database identity,
profile minimum and scheduler OFF, then would launch one worker on an explicit
private bind address. It never migrates an existing database. Temporary storage
is not durable deployment storage; create a fresh reviewed workspace on the
actual dedicated Backend host rather than copying an unknown persistent DB.

Portable reference: [manifest](task7b2-readiness-evidence/source-manifest.json),
[digest](task7b2-readiness-evidence/source-manifest.sha256),
[local build metadata](task7b2-readiness-evidence/build-metadata.json),
[nonsecret readiness results](task7b2-readiness-evidence/readiness-status.json).
Documentation/evidence changes do not alter canonical runtime source identity.

Commands to prepare/collect evidence on the actual hosts are read-only with
respect to their checkout/model; they write only new private temporary evidence.
Do not run a model, open a serial port, flash, reset, calibrate, pull or clean Git.
Supply actual absolute paths and approved model hash; none is inferred here.

```bash
# On the actual Pi, for read-only identity collection, NOT app startup:
umask 077; set +x
read -r -p 'Actual Pi checkout absolute path: ' PI_ROOT
read -r -p 'Actual Pi virtualenv Python absolute path: ' PI_PYTHON
read -r -p 'Actual .eim absolute path: ' PI_MODEL
PI_BUILD_DIR="/tmp/task7b-build-$(date -u +%Y%m%dT%H%M%SZ)-$$"
"$PI_PYTHON" -B "$PI_ROOT/scripts/task7b_preflight.py" manifest \
  --output "$PI_BUILD_DIR" --artifact "$PI_MODEL"
git -C "$PI_ROOT" branch --show-current
git -C "$PI_ROOT" rev-parse HEAD
git -C "$PI_ROOT/firmware" rev-parse HEAD
"$PI_PYTHON" -V
"$PI_PYTHON" -m pip freeze > "$PI_BUILD_DIR/python-freeze-private.txt"
sha256sum "$PI_MODEL"  # compare to approved model identity; not yet supplied
read -r -p 'Actual existing Pi unit name: ' ACTUAL_PI_UNIT
systemctl show "$ACTUAL_PI_UNIT" -p MainPID -p WorkingDirectory -p FragmentPath
journalctl -u "$ACTUAL_PI_UNIT" -b --no-pager -o short-iso \
  | rg -i 'ELF|SHA256|firmware|MC-38|RELAY|SESSION_READY' \
  > "$PI_BUILD_DIR/available-boot-and-safety-evidence.txt"
# For a USER service, use systemctl/journalctl --user consistently instead.
```

No `.eim` is available in the local checkout. Firmware gitlink is
`03450219a433771e9b96d2fe265592d272ed4eeb`; local BIN/ELF candidates have different
hashes between build directories. Neither candidate proves the flashed image.
Match deployment/flash record, physical device identity and available boot image
digest to the approved binary; absent that chain, keep firmware **UNVERIFIED**.
Do not use `esptool`, `idf.py monitor`, UART probing or read-flash as a supposedly
passive check: opening/resetting the attached MCU may affect the cabinet.

Compare approved and newly collected manifests on a review host. This checks
missing, changed and extra allowlisted entries for a selected component. Repeat
for `backend`, `pi`, `mobile`, `firmware`, retaining each result privately.

```bash
read -r -p 'Approved packet source-manifest.json absolute path on review host: ' APPROVED_MANIFEST
read -r -p 'Collected host source-manifest.json absolute path on review host: ' COLLECTED_MANIFEST
python3 - "$APPROVED_MANIFEST" "$COLLECTED_MANIFEST" pi <<'PYIDENTITY'
import hashlib,json,sys
from pathlib import Path
reference=Path(sys.argv[1]); observed=Path(sys.argv[2]); component=sys.argv[3]
assert hashlib.sha256(reference.read_bytes()).hexdigest() == 'e2e7c42df517c6f991e6c7fa3d5dc016449edf296713e695ec65e56681de7a58'
prefix={'pi':'edge/pi_gateway/','backend':'backend/','mobile':'mobile/'}
def selected(document):
    return {(r['scope'],r['path']):(r['sha256'],r['executable'])
      for r in document['files'] if (r['scope']=='firmware' if component=='firmware'
        else r['scope']=='root' and (r['path'].startswith(prefix[component])
          or r['path'] in {'requirements.txt','requirements-dev.txt','pyproject.toml'}))}
expected=selected(json.loads(reference.read_text())); actual=selected(json.loads(observed.read_text()))
differences=sorted(k for k in expected.keys()|actual.keys() if expected.get(k)!=actual.get(k))
print(json.dumps({'component':component,'differences':differences,'pass':not differences}))
assert expected and not differences
PYIDENTITY
```

Also review the full manifest, dirty/untracked status, launch scripts, dependency
versions, OS/architecture, shelf/ROI/calibration/model hashes and effective
configuration. Component equality alone does not certify ignored files or native
dependencies. Backend source 0019 / Flutter `1.0.0+1` are local source facts, not
deployed build attestations. Record phone APK/IPA build/signing identity where
available; Flutter version and compiled defines; app connection editor's effective
origin. Saved secure storage overrides compiled `BASE_URL`; the local default
`http://192.168.0.102:8000` is not an approved TEST destination.

### Exclusive TEST routing and configuration verification

On the actual Pi, prepare a **new** mode-0600 TEST-only env without changing its
existing `.env`. Preserve all operator-reviewed known-good sensor/vision/camera/
UART/shelf settings; only isolate Backend/cabinet/device/store destinations.
Require explicit values for **every** literal `_get_*` key used in `load_settings`:
this avoids missing values being filled from the old `.env`. The installed local
python-dotenv implementation does not provide a disable-env switch; do not assume
`PYTHON_DOTENV_DISABLED` is supported on the deployed Pi.

Read-only completeness check (no `app.py`, store constructors or hardware imports):

```bash
"$PI_PYTHON" -B - "$PI_ROOT" "$PI_TEST_PRIVATE_ENV" <<'PYENV'
import ast,sys
from pathlib import Path
from dotenv import dotenv_values
tree=ast.parse((Path(sys.argv[1])/'edge/pi_gateway/config.py').read_text())
keys={n.args[0].value for n in ast.walk(tree) if isinstance(n,ast.Call)
  and isinstance(n.func,ast.Name) and n.func.id.startswith('_get_') and n.args
  and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str)}
values=dotenv_values(sys.argv[2],interpolate=False)
missing=sorted(k for k in keys if values.get(k) is None)
print({'required_explicit_keys':len(keys),'missing':missing}); assert not missing
PYENV
```

Before launching, independently review all values. Required TEST destinations:
`BACKEND_BASE_URL` equals the approved TEST origin; `CABINET_ID/CABINET_CODE` and
`DEVICE_CODE/DEVICE_KEY` match the new marker/credentials; `PI_QUEUE_DB_PATH` and
`EVENT_LEDGER_DB_PATH` are the **same new absolute TEST file**, outside existing
stores. Both `EIM_MODEL_PATH` and legacy `AI_MODEL_PATH` must be explicit. No
production device key, customer credentials or Backend signing key belongs on Pi.

After separate startup approval, use the clean-environment Pi command below.
Run no second gateway. Compare the effective process environment locally to the
complete reviewed TEST env without exporting secret values:

```bash
# FUTURE READ-ONLY configuration verification, after approved TEST startup:
PI_PID=$(systemctl --user show "$PI_TEST_UNIT" -p MainPID --value)
"$PI_PYTHON" -B - "$PI_PID" "$PI_TEST_PRIVATE_ENV" "$PI_ROOT" <<'PYEFFECTIVE'
import ast,json,sys
from pathlib import Path
from dotenv import dotenv_values
pid=int(sys.argv[1]); assert pid>1
tree=ast.parse((Path(sys.argv[3])/'edge/pi_gateway/config.py').read_text())
keys={n.args[0].value for n in ast.walk(tree) if isinstance(n,ast.Call)
  and isinstance(n.func,ast.Name) and n.func.id.startswith('_get_') and n.args
  and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str)}
expected=dotenv_values(sys.argv[2],interpolate=False)
actual=dict(item.split('=',1) for item in Path(f'/proc/{pid}/environ').read_text().split('\0') if '=' in item)
mismatch=sorted(k for k in keys if expected.get(k) is None or actual.get(k)!=expected[k])
print(json.dumps({'checked_keys':len(keys),'mismatched_keys':mismatch})); assert not mismatch
PYEFFECTIVE
```

No environment values belong in shared output. Also compare the reviewed
file's cabinet/device/Backend destinations against the TEST marker/credentials;
matching a wrongly prepared file is not sufficient. Validate Backend process
DATABASE_URL against marker, flags, explicit minimum and one-worker command;
check `/proc/<pid>/cwd` and executable too. Wrong/missing value is NO-GO, not
permission to edit production.

Before any QR scan, `task7b_capture.py verify-origin` must return the new TEST
cabinet using its unique test device key. Flutter must authenticate only its test
customer against that same origin, show its zero/test wallet and test cabinet,
and use this origin for REST **and** WS. Enable no demo/mock UI path. On a dedicated
isolated network/VLAN or reviewed host firewall, deny Pi/phone/API access to
production API/DB/payment endpoints and allow only TEST origin, necessary TEST
terms HTTPS and reviewed infrastructure. No network rule was applied here;
addresses, firewall ownership/rules, routing/DNS and actual connections are still
operator inputs. Random TEST JWT/device credentials add protection but do not
replace network isolation. Existing top-up/payment paths are mock credit/internal
wallet ledger operations; these new stores contain no provider account setup.

### TEST terms hosting and publication readiness

Both workspaces contain a `terms-site` bundle with exact content at
`<SHA256>.txt` and `content-manifest.json`. SHA-256:
`dfd9cba7a5815c2e945f6bf1162fc5bc954dce48175480fad92663ebfb2fb1c4`.
Version is unique per workspace, prefixed TEST-ONLY. This is synthetic content,
not approved legal terms. Its bytes/encoding/hash checks passed offline.

Reproducible hosting method, **future dedicated TEST host only**: deploy these
unchanged bytes under `/terms/<SHA256>.txt` on an operator-controlled static HTTPS
host using an existing publicly trusted certificate accepted by both Backend's
default HTTPX trust and the phone. No redirects, authentication, transformations,
compression or mutable alias. A content-addressed write-once deployment plus both
client hash checks detects replacement. Do not install a global CA, use `curl -k`,
disable Flutter TLS, or invent a domain/approval. Example location inside that
host's separately approved TLS virtual host (not installed/validated here; Nginx
is unavailable locally):

```nginx
location = /terms/dfd9cba7a5815c2e945f6bf1162fc5bc954dce48175480fad92663ebfb2fb1c4.txt {
    alias /APPROVED_TEST_BUNDLE/dfd9cba7a5815c2e945f6bf1162fc5bc954dce48175480fad92663ebfb2fb1c4.txt;
    default_type text/plain;
    charset utf-8;
    gzip off;
    add_header Cache-Control "public, max-age=31536000, immutable";
}
```

After host-specific configuration approval, `nginx -t` must pass before that
dedicated TEST host is started/reloaded. Capture certificate chain/hostname and
server/config identity. With the actual immutable HTTPS URL supplied:

```bash
# Future TEST network access only, no production configuration changes:
read -r -p 'Actual trusted immutable TEST HTTPS URL: ' TEST_TERMS_URL
HTTP_CODE=$(curl --silent --show-error --fail --max-time 15 --max-redirs 0 \
  --proto '=https' -H 'Accept-Encoding: identity' -D "$TEST_SPACE/terms-headers.txt" \
  -o "$TEST_SPACE/terms-fetched.txt" -w '%{http_code}' "$TEST_TERMS_URL")
test "$HTTP_CODE" = 200
cmp "$TEST_SPACE/test-terms.txt" "$TEST_SPACE/terms-fetched.txt"
python3 - "$TEST_SPACE/terms-headers.txt" <<'PYMEDIA'
from pathlib import Path
import sys
headers=Path(sys.argv[1]).read_text().lower().replace(' ','')
assert any(line.strip() in ('content-type:text/plain;charset=utf-8','content-type:text/plain') for line in headers.splitlines())
PYMEDIA
# Then use §3's existing CLI with this workspace's version/hash and TEST-only
# approver/reference labels, after check-db. It independently fetches/verifies.
```

Registration is authorized only for the identified TEST database, after HTTPS
verification. No trusted host was supplied, so **no TEST document was registered**.
Flutter must load/display/hash these bytes and record consent through its explicit
checkbox/Accept flow. Capture owner-scoped acceptance history and immutable
URL/hash/version/server timestamp. Current valid consent survives later fetch
outage; stale/mismatched/new content cannot gain consent. Real activation stays
blocked independently of the TEST workflow.

### Hardware securing and abort signoff — required before P00

Qualified operator must record identity/time, cabinet ID and a signed procedure:

- ESP32 wiring/UART owner, regulated power, enclosure, relay contact ratings,
  electromagnetic lock voltage/current, electrical protection and actual relay
  polarity checked against source; no exposed energized wiring.
- MC-38 actual NO/NC wiring, mounting/alignment and physical open/closed agreement
  verified under an approved safe procedure. No magnet/sensor spoofing or forced
  GPIO. Source relay state is not independent proof of mechanical engagement.
- Cabinet initially closed and independently secure; authorized safe securing
  method/operator available throughout. Record real lock engagement separately
  from MC-38 closed state, relay command and Backend `lock_confirmed` evidence.
- Lock behavior on Pi/ESP32/lock-supply power loss and safe restoration method
  established by a qualified hardware operator. Do not discover it by pulling
  power. Unknown fail-safe behavior blocks all power-interruption scenarios.
- Known stock, model labels, shelf/camera/ROI/calibration hashes match; Pocky
  remains 54 ± 5 g. No calibration/sensor/tracker/firmware changes authorized.

Abort immediately for wrong origin/store/customer, duplicate money/stock movement,
unknown door/lock state, an unexpected unlock, unresolved checkout or mismatched
evidence. Deny new admission, keep cabinet attended and use only the approved
normal close/securing procedure. If the door cannot close or lock, isolate public
access and call the qualified operator; do not cut power, repeatedly unlock,
force the door/relay, forge ACKs, mark orders paid, or delete pending data.

For open doors, stop the test and close normally only when safe; do not restart
Pi/ESP32 as an improvised cure. Failed unlock: no purchase/door-open evidence may
be synthesized. Interrupted checkout: preserve the same Backend DB, Pi stores,
session/final/outbox IDs, evidence and top-up keys; restore connectivity and allow
the existing verified recovery path after securing. Power interruption: attended
securing/electrical SOP first, no software command can replace it. RESTORE/FLASH/
ERASE/NVS CLEAR/GPIO writes, kill -9, reboot and uncontrolled power operations are
destructive or hardware-affecting and excluded. §7 commands require separate
scenario approval; no fault injection is authorized by first-baseline approval.

### Backup / restore readiness

Actually rehearsed in new stores only:

- `/private/tmp/task7b-backup-7b2-f31f1128f6`: SQLite CLI `.backup`/`.restore`, all
  33 tables equal; fresh socket-only PostgreSQL 17 base→0019, populated test ledger,
  `pg_dump --serializable-deferrable`, single-transaction restore to a new DB,
  all 33 tables equal; private PG stopped. No roles/grants recovery certified.
- `/private/tmp/task7b-pi-backup-7b2-6c00d5a136`: six real-schema tables, confirmed
  TEST event, two pending Outbox entries, immutable final, checkout state, vision
  state and two commit receipts. Source/backup/temporary restore have identical
  full-row hashes and integrity/FK checks. No BackendClient/worker/camera/UART was
  started. These synthetic records were never sent to any server.

Use §9's service-stop/SQLite `.backup` and PostgreSQL snapshot commands only after
separate maintenance approval. Discover exact Backend/Pi writer units and every
distinct database path first. Quiesce shopping/finalization, secure the cabinet,
stop the identified writers (including external jobs), and preserve file ownership,
permissions, revision/build identity and session/final/idempotency records.
If the existing Pi has separate ledger/queue paths, back up BOTH without merging
or switching them. Inventory and active sessions are in the Backend snapshot;
Pi checkout/final/vision/Outbox recovery tables are in the Pi snapshots. SQLite
copies do not capture RAM, camera state or ESP32 NVS; reconcile rather than assume.

Require `PRAGMA integrity_check` = exactly `ok`, no FK rows, full schema/table-row
comparison on a **new temporary restored file**, wallet reconciliation and preserved
order/debt/repayment/final/outbox identities. PostgreSQL restore must target a
new temporary DB, verify actual server/database name, revision, rows/invariants;
no `--clean`, no downgrade, no overwrite of active stores. Keep application/Pi
stopped against restored verification copies. Do not resume hardware until the
same original stores and current physical/session state are reconciled.

### Exact first physical baseline commands — NOT EXECUTED

These commands are for a separately approved P00, after the applicable gates are
signed. Use Bash. Prepared paths below exist only on this macOS workstation; on
another dedicated Backend host recreate/verify the workspace and substitute its
absolute paths. The explicit bind IP must be on the approved TEST network, not
guessed. **Select one host launch method only**: the code below uses Linux systemd;
the macOS alternative follows it. Service-manager/host identity is not yet supplied.

```bash
umask 077; set +x
ROOT=/Users/thanhhoa/Documents/Backend
PYTHON="$ROOT/.venv313/bin/python"
TEST_SPACE=/private/tmp/task7b-ready-baseline-f31f1128f6
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
source "$TEST_SPACE/private-backend-env.sh"
TEST_ID=$(jq -r .test_id "$TEST_SPACE/workspace.json")
TEST_BACKEND_PORT=19080
read -r -p 'Approved dedicated TEST bind IP: ' TEST_BIND_IP
TEST_ORIGIN="http://$TEST_BIND_IP:$TEST_BACKEND_PORT"
TEST_API="$TEST_ORIGIN/api/v1"
TEST_API_UNIT="svm-task7b-api-$TEST_ID-off"
# LINUX SYSTEMD ONLY. SERVICE START requires physical-baseline approval.
systemd-run --user --unit="$TEST_API_UNIT" --property=Restart=no \
  /usr/bin/env -i PATH="$PATH" /bin/bash "$TEST_SPACE/start-api-reviewed.sh" \
  "$TEST_SPACE" "$ROOT" "$PYTHON" "$TEST_BIND_IP" "$TEST_BACKEND_PORT" false
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" \
  verify-origin --origin "$TEST_ORIGIN"
# Verify actual process DB/minimum/flags, isolation and credentials as above.
```

If this macOS workstation is explicitly approved as the dedicated TEST Backend,
use the same variables/checks above but **replace** the systemd start with this
single private process. No second server or production port. The PID file is for
this TEST process only; verify PID/command/listener before any future signal.

```bash
# MACOS ONLY, FUTURE APPROVED API START; not executed here.
test ! -e "$TEST_SPACE/api-off.pid"
/usr/bin/env -i PATH="$PATH" /bin/bash "$TEST_SPACE/start-api-reviewed.sh" \
  "$TEST_SPACE" "$ROOT" "$PYTHON" "$TEST_BIND_IP" "$TEST_BACKEND_PORT" false \
  > "$TEST_SPACE/api-off.log" 2>&1 &
TEST_API_PID=$!
printf '%s\n' "$TEST_API_PID" > "$TEST_SPACE/api-off.pid"
ps -p "$TEST_API_PID" -o pid=,comm=
lsof -nP -a -p "$TEST_API_PID" -iTCP -sTCP:LISTEN
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" \
  verify-origin --origin "$TEST_ORIGIN"
# Capture its private wrapper identity log and REST minimum/flags; /proc and
# journalctl checks are Linux-only. Never print a complete process environment.
```

For later separately approved macOS stop/restart/ON checkpoints: verify the saved
PID belongs to this exact TEST listener, use `kill -TERM "$TEST_API_PID"`, wait for
graceful exit and recheck DB/physical quiescence. Relaunch the identical wrapper,
same stores/bind/port, with a new PID/log file and approved `false`/`true` argument.
Do not substitute systemd commands on macOS or issue a signal against an unverified
PID. Pi remains a separately identified Linux service. No stop/start was done here.

Start the **single** approved TEST Pi gateway with its complete new env and new
same-path recovery stores, only after safely stopping the identified original
gateway and taking its coordinated snapshot. This step opens hardware; it has
not been performed. On Pi (actual paths/TEST settings already reviewed):

```bash
# HARDWARE-AFFECTING FUTURE START; explicit P00 approval and securing required.
PI_TEST_UNIT="svm-task7b-pi-$PI_TEST_ID"
systemd-run --user --unit="$PI_TEST_UNIT" --property=Restart=no \
  /usr/bin/env -i PATH="$PATH" /bin/bash -c \
  'set -euo pipefail; set -a; source "$1"; set +a; cd "$2/edge/pi_gateway"; exec "$3" -B app.py' \
  _ "$PI_TEST_PRIVATE_ENV" "$PI_ROOT" "$PI_PYTHON"
systemctl --user status "$PI_TEST_UNIT" --no-pager
journalctl --user -u "$PI_TEST_UNIT" -n 100 --no-pager
```

On the reviewed Flutter build host/dedicated test phone, after startup approval:

```bash
cd "$ROOT/mobile"
flutter devices
read -r -p 'Approved dedicated test phone device ID: ' TEST_FLUTTER_DEVICE_ID
flutter run -d "$TEST_FLUTTER_DEVICE_ID" --dart-define="BASE_URL=$TEST_ORIGIN" \
  --dart-define=API_PREFIX=/api/v1
```

Set/verify effective origin in the app's connection editor and login with the
`baseline` test credentials. Do not scan the QR yet.

Fund only the new baseline wallet through the TEST API, preserving its request/key:

```bash
CASE=baseline
CASE_DIR="$TEST_SPACE/evidence/P00"
mkdir -p -m 700 "$CASE_DIR"
jq '.cases.baseline|{email,password}' "$TEST_SPACE/private-credentials.json" \
  > "$TEST_SPACE/private-P00-login-request.json"
curl -fsS "$TEST_API/auth/login" -H 'Content-Type: application/json' \
  --data-binary "@$TEST_SPACE/private-P00-login-request.json" \
  > "$TEST_SPACE/private-P00-login-response.json"
TEST_ACCESS_TOKEN=$(jq -er .access_token "$TEST_SPACE/private-P00-login-response.json")
TEST_USER_ID=$(jq -er .cases.baseline.user_id "$TEST_SPACE/private-credentials.json")
TEST_WALLET_ID=$(jq -er .cases.baseline.wallet_id "$TEST_SPACE/private-credentials.json")
TEST_TOPUP_KEY="TEST-$TEST_ID-P00-initial-credit"
printf '%s\n' "$TEST_TOPUP_KEY" > "$CASE_DIR/topup-key.txt"
printf '%s\n' '{"amount":"100000"}' > "$CASE_DIR/topup-request.json"
customer_get() { curl -fsS "$TEST_API/$1" -H "Authorization: Bearer $TEST_ACCESS_TOKEN"; }
customer_get debts/summary > "$CASE_DIR/summary-zero.json"
customer_get "wallets/users/$TEST_USER_ID" > "$CASE_DIR/wallet-zero.json"
"$PYTHON" -B - "$CASE_DIR" "$TEST_SPACE/readiness-profile.json" <<'PYZERO'
import json,sys
from decimal import Decimal
from pathlib import Path
directory=Path(sys.argv[1]); summary=json.loads((directory/'summary-zero.json').read_text())
wallet=json.loads((directory/'wallet-zero.json').read_text()); profile=json.loads(Path(sys.argv[2]).read_text())
assert Decimal(wallet['balance'])==0 and summary['outstanding_debt_total']==0
assert not summary['debt_settlement_enabled'] and summary['minimum_balance']==profile['minimum_balance']
PYZERO
# TEST API WRITE — same key/body on any uncertain retry; never invent a new key.
curl --fail-with-body -sS --max-time 30 "$TEST_API/wallets/users/$TEST_USER_ID/topup" \
  -H "Authorization: Bearer $TEST_ACCESS_TOKEN" -H "Idempotency-Key: $TEST_TOPUP_KEY" \
  -H 'Content-Type: application/json' --data-binary "@$CASE_DIR/topup-request.json" \
  > "$CASE_DIR/topup-first.json"
customer_get debts/summary > "$CASE_DIR/summary-funded.json"
jq -e '.debt_settlement_enabled==false and .outstanding_debt_total==0 and .purchase_eligible==true' \
  "$CASE_DIR/summary-funded.json"
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" snapshot \
  --user-id "$TEST_USER_ID" --output "$CASE_DIR/backend-before.json"
# Generate the TEST-only QR with §3's offline command if not already prepared.
# OPERATOR CHECKPOINT: sign P00 before row, closed/secure/idle, one UART owner,
# matching stock/prices, effective 50k baseline minimum and both flags OFF.
# ONLY NOW, after approval: scan the new TEST QR in Flutter; normal open;
# Milo x2 + Pepsi x1 + Nabati x1 + Pocky x1; normal close. No scripted UNLOCK.
```

Collect the actual session UUID from Flutter/Backend. Run §5's snapshot, lifecycle,
order, ledger, receipt/ACK, inventory and read-only Pi journal/Outbox commands using
that UUID and this `CASE_DIR`. Record WS versions, including disconnect recovery if
it occurs naturally. Do not fabricate session/final payloads or infer success from
ACK alone. P00 PASS requires: total60k/charged60k/no debt, wallet40k; one paid order,
one purchase debit, correct five-item stock decrements, final ACK COMPLETED,
Outbox acknowledged, Pi ready only after safe close/lock, and independently observed
secure cabinet. Any financial, identity or safety mismatch is FAIL/ABORT.

### Ordered next scenarios and optional 12k profile

1. **P00 OFF normal purchase**, then **P00 after/recovery verification** above.
   Do not proceed to ON if any field or hardware check fails. Restock through the
   approved physical/operator + audited TEST refill workflow in §6 between fully
   reconciled sessions; do not reseed inventory or manipulate recovery stores.
2. **ON activation checkpoint**, only with separate approval: verify same TEST DB,
   hosted TEST terms/registry, current explicit consent for the `partial` customer,
   zero unintended pending commerce and closed/secure cabinet. Stop ONLY the TEST
   API unit; use the identical wrapper/DB/port with a distinct `...-$TEST_ID-on`
   unit and final argument `true`; retain `DEBT_PROCESSING_JOB_ENABLED=false`.
   Verify process identity/flags and origin again. This command is NOT run here.
   P01 may test missing consent with an independently funded `consent` user; it
   must return TERMS_REQUIRED without an unlock. Login/top-up stay available.
3. **P03 partial:** use fresh `partial` customer, TEST consent, wallet50k and
   verified physical60k basket. Use §5 login/top-up/capture commands with
   `CASE=partial` and its own stable key/body. Charge50k, one OPEN debt10k, wallet0,
   PARTIALLY_PAID, immutable total60k/charged50k/debt_original10k. ACK COMPLETED
   means settled, not paid; Pi gate release still requires real close/lock proof.
4. **P04 blocked:** scan the same TEST QR with this debtor only after approval;
   expect HTTP409 primary UNPAID_ORDER_EXISTS, all applicable blockers including
   OUTSTANDING_DEBT, wallet0, required_topup=debt10k+Backend minimum. No new
   authorized/pending session, UART unlock or change in financial/inventory rows.
5. **P05/P06 repay/minimum:** same user top-up50k via §5 with a saved key/body;
   debtPAID, one repayment debit/allocation10k, wallet40k, orderPAID, original
   receipt unchanged and remaining0. Read Backend summary. In the 50k baseline
   another10k is required; use **returned required_topup**, not a client constant,
   then verify zero blockers/eligibility before another approved scan. Replaying
   the original top-up must return its stored response with no new ledger rows.
6. **P11/P12/P15 and duplicates:** separate supervised fault/restart approval,
   closed/secure checkpoint, backups and preserved same stores/units first.
   Use §7's `systemctl --user restart "$TEST_API_UNIT"` or
   `systemctl --user restart "$PI_TEST_UNIT"`, observe with `systemctl --user is-active`
   and `journalctl --user -u ...`, then recover receipt/summary/ACK via §5 GETs.
   Recovery is restart/reconnect of the SAME reviewed unit/DB/keys; if a transient
   unit disappeared, stop and inspect rather than guessing its recreation. Reuse
   original Outbox final and top-up keys; no manually generated final or new-key
   retry. Lost-response proxy, deliberate WS faults and power loss remain separate
   optional approvals, never part of automatic first-test execution.

Exact future ON checkpoint command after step 2's gates (not executed):

```bash
# FEATURE ACTIVATION / TEST SERVICE CHANGE — separate ON-scenario approval.
# All sessions reconciled, safe cabinet, hosted TEST consent already verified.
"$PYTHON" -B "$ROOT/scripts/task7b_preflight.py" check-db --workspace "$TEST_SPACE"
systemctl --user stop "$TEST_API_UNIT"
TEST_API_UNIT="svm-task7b-api-$TEST_ID-on"
systemd-run --user --unit="$TEST_API_UNIT" --property=Restart=no \
  /usr/bin/env -i PATH="$PATH" /bin/bash "$TEST_SPACE/start-api-reviewed.sh" \
  "$TEST_SPACE" "$ROOT" "$PYTHON" "$TEST_BIND_IP" "$TEST_BACKEND_PORT" true
"$PYTHON" -B "$ROOT/scripts/task7b_capture.py" --workspace "$TEST_SPACE" \
  verify-origin --origin "$TEST_ORIGIN"
customer_get debts/summary > "$CASE_DIR/summary-after-approved-activation.json"
jq -e '.debt_settlement_enabled==true' "$CASE_DIR/summary-after-approved-activation.json"
# Independently verify PID environment: same TEST database and explicit minimum,
# DEBT_PROCESSING_JOB_ENABLED=false; no hardware readiness inferred from HTTP200.
```

The optional profile uses its **separate** prepared workspace, cabinet/user/device
credentials, signing key, env and Pi namespace; never switch an active cabinet
session between DBs. Re-run the OFF baseline and identity checks in that namespace
after approval. P17_12K: no debt/unpaid order, other eligibility clear, wallet11999
→ rejected/minimum12000/required1; same user's next1 credit → wallet12000/eligible.
P18_12K: after an approved real partial50k/60k settlement, debt10k/wallet0 → required22k;
top-up10k clears debt but wallet0/required12k; top-up11999 → required1; next1 → eligible.
No live minimum or timestamps are changed. Reminder/write-off time travel is
excluded; use existing isolated clock-controlled tests, scheduler remains OFF.

### Evidence template and final preparation assessment

[CSV](task7b-physical-evidence.csv) retains all prior columns and adds execution
order, profile, observed Backend minimum, gate reference, operator securing
confirmation, DB/network identity, backup evidence, manifest and approval reference.
Dedicated `pass_criteria` and `fail_abort_criteria` columns define auditable outcomes
for every scenario; missing evidence/signoff cannot become PASS.
There are **76 rows / 19 scenarios**, including optional P17_12K/P18_12K, each with
before/action/after/recovery phases, **all actual results and verdicts NOT RUN**.
P00 represents ordered first purchase plus full payment/ACK/inventory/lock validation;
later scans, activation and faults require their recorded approvals.

Each row still needs session/test/build IDs, wallet/ledger, order/debt/repayment,
receipt/lifecycle/WS versions, Pi ACK/Outbox, stock movements, independent door/lock
observations, expected/actual result, PASS/FAIL/ABORT and operator/reviewer time.
Record PASS only from real evidence, never from this plan or the software baseline.

Preparation checks: **10 existing preflight-tool tests passed** (16.572 seconds);
TEST identity/integrity/zero-state, catalog/Pocky calibration and UTF-8 bundles
checked. Both launch wrappers and **11 Bash code blocks** passed `bash -n`;
**5 Python heredocs** parsed, and manifest comparison logic passed for four local
components. No wrapper was launched; Linux `/proc` checks and live HTTPS/Nginx
hosting remain unexecuted/unverified. Restore rehearsals passed. Results and
preservation verification are recorded
in the readiness evidence. Full Backend/Pi/Flutter results remain the validated
Task 7B.1 baseline, not a claimed new physical run. No new production logic/schema,
Pi/Flutter/firmware changes, persistent DB/config edits or legal records were made.

**STOP: first physical test is still NO-GO pending the listed deployed-identity,
network, backup-boundary, operator/hardware and explicit execution approvals.**
Trusted TEST hosting/consent must additionally close before ON scenarios; genuine
legal approval is required only for later real activation and is not invented here.

## Task 7B.3 Phase 0 — operational verification only

**NO-GO for Physical E2E Phase 1.** Read-only observations below are snapshots,
not continuous proof. [Redacted status/evidence](task7b3-phase0-evidence/status.json)
records the checks and limits. Raw session IDs, device identifiers and discovery
output remain private in `/private/tmp/task7b3-phase0-yshan_dt`. No purchase,
TEST top-up, cabinet operation, device firmware access, URL/queue/session change, service
stop, migration or persistent backup was performed. No Backend/Pi runtime was
launched. ADB's local discovery daemon was started with tool approval after a
sandbox denial; CoreDevice was queried with approval. No app launch/install,
pairing, serial connection, lock/relay actuation or fault injection occurred.

### Actual observations and remaining identity gates

| Component / gate | Verified observation | Verdict / limit |
| --- | --- | --- |
| MacBook source | Branch `feat/wallet-balance-guard-realtime`, HEAD `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`; dirty tree preserved. All 619 manifest entries match tested digest `e2e7c42df517c6f991e6c7fa3d5dc016449edf296713e695ec65e56681de7a58`. | Source matches validated software baseline, not a running deployment certificate. |
| MacBook Backend runtime | Read-only process classification found no uvicorn/known Backend entrypoint; no listener on 8000/19080/19081 at observation. | No running isolated Backend identity or effective process DB binding proven. Other ports/remote deployments/unverified containers were not certified. No server was started. |
| Local configured flags/minimum | Settings read without importing the application: creation=false, scheduler=false, minimum50,000. | Configuration only; no claim about an unobserved remote process. Live config unchanged. |
| Configured normal-launcher database | Relative URL `sqlite:///./smart_vending_demo.db`; `run_backend_remote.sh` changes cwd to `backend/`, selecting `/Users/thanhhoa/Documents/Backend/backend/smart_vending_demo.db`. File is 67,760,128 bytes, 26 tables, revision **20261008_0015**; integrity `ok`, zero FK violations. | **NO-GO** for tested 0019 code. Do not start against it or migrate it in Phase 0. Existing data retained. |
| Relative-path hazard | From repository-root cwd, the same URL selects `/Users/thanhhoa/Documents/Backend/smart_vending_demo.db`, an existing zero-byte file. | Not an initialized TEST store. Avoid arbitrary-cwd launch; do not delete or initialize this file. |
| Existing purchase/recovery records | Configured store contains **one UNLOCKED session**, cabinet `CAB-DEMO-145616`; also ten REVIEW_REQUIRED finalizations attached to **cancelled** sessions. Actual IDs/timestamps retained privately. | UNLOCKED is a database record, not proof of current physical unlock. Cancelled review records are historical, not ten active purchases. Owner/operator must reconcile them with actual Pi/cabinet before switching environments; no automatic cancellation/reset. |
| Prepared isolated TEST store | `/private/tmp/task7b-ready-baseline-f31f1128f6/backend-test.sqlite`; marker/integrity verified, revision0019, 8 TEST users/wallets, balances0, no shopping sessions/orders/debts/ledger/repayments/terms. Profile50k, both flags OFF. | File isolation/zero state verified; no running Backend/Pi/phone binding established. Empty TEST state does not resolve an existing cabinet checkout. |
| Raspberry Pi | No confirmed SSH target, service name or deployed config supplied. No SSH/LAN probing performed. Local Pi `.env` is absent. Local `edge/pi_gateway/pi_gateway_queue.db` is zero bytes. | Deployed HEAD/model/store paths, active session and Outbox **UNVERIFIED**. The empty local file proves nothing about Pi recovery state. |
| Model / ESP32 | No local `.eim` or deployed path/checksum supplied. Local firmware gitlink `03450219a433771e9b96d2fe265592d272ed4eeb`; four BIN/ELF candidates match prior hashes, with differing BIN hashes between build directories. | Actual flashed binary/model identity **UNVERIFIED**. No model execution, serial open, boot/reset, read-flash or flashing used to obtain identity. |
| Flutter | Source1.0.0+1; Android ID `com.smartvending.smart_vending_app`, iOS ID `com.smartvending.smartVendingApp`. Editor daemon/analysis server observed. ADB found zero devices. CoreDevice lists three known iOS devices, all unavailable/disconnected. | No usable target identified; installed build/hash and effective REST/WS URL **UNVERIFIED**. Cached device registrations are not connected test phones. Saved app URL may override compiled default. |
| Funds/routing | Prepared TEST credentials/accounts/store are independent; inspected code uses internal wallet/mock top-up. | Exclusive Pi/phone destination and actual Backend DB binding/egress **NOT proven**. Wrong DB can affect existing wallet records even without an external payment provider. Flag OFF is not isolation. |

No current Pi Outbox was inspected; zero pending commerce cannot be asserted.
Existing Outbox delivery uses the configured Backend base URL plus stored endpoints:
changing that URL before reconciling queues can send old commerce to another
environment. Do not clear queues, create a fresh namespace to hide unfinished
checkout, replace DBs, or switch URLs automatically. Source proof/TEST zero-state
does not close the deployed-routing gate. No per-user/cabinet canary exists.

### Remaining read-only collection — not executed without target identity

Supply the actual verified Pi SSH alias/host, gateway unit and checkout/Python/model
paths; use §7B.2 identity/config checks and compare manifests. Never guess a LAN
address or accept a new SSH host key silently. For the named existing gateway,
`systemctl show ... -p MainPID -p WorkingDirectory -p FragmentPath` and existing
`journalctl` logs are metadata reads, not restart commands. Record cwd, config-file
identity and original environment precedence without exporting DEVICE_KEY/tokens.
Values loaded by python-dotenv after process start may not be represented by the
original `/proc/<pid>/environ`; missing entries are not proof of effective defaults.
Correlate original env, current file/hash/startup evidence and opened DB paths.

Resolve actual `PI_QUEUE_DB_PATH` and `EVENT_LEDGER_DB_PATH` against the gateway cwd;
do not assume they are equal or local defaults. Open **existing** stores read-only,
never through EventLedger/DurableQueue constructors (which initialize/recover data).
For non-WAL offline files use the guarded immutable-read approach; if an active
WAL/journal exists, require a reviewed consistent-read/snapshot procedure rather
than ignoring committed WAL or presenting a stale copy as current state. Inspect
all Outbox statuses/item types, session/final/checkout/vision/commit evidence and
original cabinet/session identities; keep payloads/headers private. A failed read
is UNVERIFIED/NO-GO, not an empty queue. Do not call live
`GET /device/pending-unlock` as a supposedly passive check: it can cancel stale
authorization and commit. Phase 0 made no Backend HTTP/API calls.

On the designated available phone, operator must identify installed build/artifact
and read its current connection screen without changing it. Confirm both REST and
WS use the approved isolated origin and the app uses the TEST customer/cabinet.
Do not launch a purchase, scan QR, root the phone, dump secure-storage credentials,
pair a new device or change its saved URL as an automatic verification step.

### Backup readiness / future commands — NOT EXECUTED

Actual Pi database paths/writer unit and live MacBook writer identity are still
unconfirmed. The existing Backend candidate and its recovery records must be
accounted for before any environment handover. No Backend writer was observed,
but this does not authorize stopping processes or assume every possible writer
is quiescent. Prior §7B.2 disposable Backend SQLite/PG and nonempty Pi restore
rehearsals passed; **no persistent store was backed up or restored in Phase 0**.

Future approved maintenance sequence: responsible operator confirms safe secure
cabinet and a reconciled/recorded session boundary; identify exact Backend PID and
Pi unit; confirm no in-flight financial write; gracefully stop only those writers
after separate approval. On Mac, verify PID+cwd+listener before `kill -TERM` (never
`pkill python`/kill -9); on Pi use `sudo systemctl stop "$ACTUAL_PI_UNIT"` only at
the approved physical boundary. Do not stop Pi while the door/lock state is unknown
as a repair. Jobs remain OFF. Capture/reconcile both Pi stores if separate.

For each distinct **confirmed** SQLite path, after that approval/quiescence:

```bash
# FUTURE APPROVED BACKUP, not a Phase 0 action. Select the confirmed actual path.
test -f "$SOURCE_SQLITE"
umask 077
BACKUP_DIR=$(mktemp -d /tmp/task7b3-backup-XXXXXXXX)
BACKUP="$BACKUP_DIR/snapshot.sqlite"
RESTORE="$BACKUP_DIR/restore-check.sqlite"
test ! -e "$BACKUP" && test ! -e "$RESTORE"
sqlite3 -readonly "$SOURCE_SQLITE" ".backup '$BACKUP'"
sqlite3 -readonly "$BACKUP" 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
sqlite3 "$RESTORE" ".restore '$BACKUP'"
sqlite3 -readonly "$RESTORE" 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
# Require exactly ok and no FK rows. No app/Pi runs against the restore.
```

Then compare complete schema/table rows/invariants on backup/new restore, revision,
inventory, wallet ledger/order/debt allocations, active session and all Pi ledger/
Outbox/final/checkout/vision/commit identities. Preserve original keys and state,
file permissions/config/build references. RAM/ESP32 NVS are not in SQLite backups.
Never `.restore` over an existing/active DB, checkpoint/change journals, run a
migration, erase data or restore an older balance to remove debt. PostgreSQL future
procedure remains §9 if the confirmed deployment actually uses PG; the unrelated
local PG daemon was not queried or modified.

### Hardware operator signoff — currently missing

Before asking for P00 execution approval, record operator identity/time, cabinet
and the following **current observations / known procedures**. No actuation or
trial securing/power test is authorized in Phase 0:

- Door visually fully closed; fresh existing MC-38 evidence agrees (source GPIO5
  LOW=closed; actual wiring/mounting must be confirmed). Historical DB state is not
  a fresh sensor reading.
- Relay/electromagnetic lock condition and physical securing independently known;
  source GPIO4 relay command/`lock_confirmed` alone does not prove engagement.
- Documented safe manual securing method, trained authorized operator physically
  present, no public access, no exposed live wiring, known-good rated power supply.
- Known lock behavior on power loss and approved emergency/recovery procedure.
  Do not pull power, open the door, force GPIO/relay, use a magnet to spoof MC-38,
  probe UART or reset ESP32 to test these assumptions now.

Unknown securing/door/lock/power/operator state means NO-GO, regardless of software
test success. Keep hardware attended if uncertainty is reported; no automated
recovery or financial/session cleanup is authorized in this phase.

### Exactly one proposed first test: P00, OFF normal purchase — NOT RUN

This is the only Phase 1 test proposed here. Keep creation=false, scheduler=false,
minimum50,000 VND; optional12k, debt-enabled, retry/fault and other scenarios from
older sections are **not selected/authorized**.

1. **Preconditions:** close all identity/isolation/operator/backup gates above;
   reconcile the original UNLOCKED record and actual Pi recovery state through
   separately approved work. No unresolved cabinet purchase or wrong-environment
   Outbox remains. Verify the explicit isolated TEST DB/process, source/model/
   firmware/phone identity, both flags OFF, minimum50k, one gateway/UART owner,
   stock/calibration and fresh closed/secure/ready state. TEST terms hosting/legal
   approval is not a requirement for this debt-free OFF test.
2. **After explicit P00 approval only:** use the reviewed Mac TEST wrapper and Pi/
   Flutter startup commands in §7B.2 with verified actual paths/origin; do not use
   the default relative database/normal launcher. Credit only the fresh baseline
   TEST wallet to100k through the internal TEST top-up, recording its stable key
   and committed response. Login on the dedicated phone. Do not create real funds.
3. **One operator purchase:** confirm the TEST cabinet/customer/origin, scan its
   TEST QR once, open normally, take Milo×2, Pepsi×1, Nabati×1, Pocky×1, verify
   confirmed live cart **4 types · 5 items / 60k**, then close normally. No forced
   lock/sensor action, second purchase, return scenario or intentional fault.
4. **Expected:** Backend total/charged60k, wallet40k, one PAID order/purchase debit,
   no debt/repayment. Inventory decreases by those exact SKU quantities without
   duplicate movement. Lifecycle/receipt confirms paid; authoritative ACK COMPLETED
   plus independent safe door/lock evidence allows Pi ready. Flutter shows Backend
   success/current balance, not success inferred solely from ACK.
5. **Evidence:** use only P00's before/action/after/recovery rows in the existing
   [CSV](task7b-physical-evidence.csv). Capture test/build/session IDs, minimum/flags/
   routing/database proof, wallet/ledger/idempotency, order/debt/repayment counts,
   receipt/lifecycle and WS versions, Pi ACK/Outbox, inventory before/after,
   fresh door/MC-38/lock/relay observations, operator/time/approval and backups.
   All physical rows remain NOT RUN in this phase.
6. **PASS:** every financial/inventory/safety/identity expectation matches, no
   unresolved session/event, cabinet independently secure, original evidence intact.
   Missing evidence/signoff is incomplete/blocked, never PASS. Any wrong origin,
   unsafe state, duplicate charge/movement or false paid/ready claim is FAIL/ABORT.
7. **Abort/recovery:** stop further admission, keep attended, close/secure only by
   the approved normal/operator procedure if safe. Preserve same DBs, queues,
   session/final/event and top-up keys. No speculative retry/new credit, service
   restart, power cut, state reset or restore over active data. Request separate
   recovery approval; unresolved checkout never becomes success through cleanup.

**STOP after Phase 0.** Existing 1,320 Backend/Pi and103 Flutter passing baseline
is retained, not rerun or presented as deployed/physical evidence. Source,
configuration, existing data, firmware and working-tree changes were preserved.
Actual host/device/operator inputs and explicit Phase 1 approval are still needed.
