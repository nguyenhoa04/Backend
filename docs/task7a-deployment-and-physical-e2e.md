# Task 7A: deployment readiness and physical E2E preparation

Audit date: 2026-10-16. Branch: `feat/wallet-balance-guard-realtime`.
HEAD: `b2930c2d16a483f1fe10f0885e6c65e74c85c56f`, with existing uncommitted
Backend, Flutter, Pi test, documentation, database, and firmware changes.
The HEAD alone does **not** identify the current implementation; retain a reviewed
working-tree artifact and its checksums before deploying it.

**Assessment: NO-GO for activation or physical testing now.** This task prepares
instructions; none of the physical, backup, restore, service, firewall, or
deployment commands below was executed. No repository migration, application
logic, existing configuration, database, or firmware was changed by this task.
Only temporary migration copies and disposable databases were used for rehearsal.
Physical testing, historical migration edits, and feature activation require
separate approval. The scheduler remains disabled throughout the proposed
physical tests.

## 1. Verified PostgreSQL failure and proposed repair

`backend/migrations/versions/20260322_0001_initial_schema.py` declares nine generic
`sa.Enum` objects. `upgrade()` explicitly calls `.create(bind, checkfirst=True)`
on all nine, then passes the same enum objects to `op.create_table()`. PostgreSQL
table creation invokes the native enum creation hook again, without the earlier
existence check. The first failing table is `cabinets`:

```text
psycopg.errors.DuplicateObject: type "cabinet_status" already exists
CREATE TYPE cabinet_status AS ENUM ('active', 'inactive', 'maintenance')
```

The smallest proposed repair to **this defect** is to give the existing explicit
creation calls sole ownership of enum creation:

```python
from sqlalchemy.dialects import postgresql

cabinet_status = postgresql.ENUM(
    "active", "inactive", "maintenance", name="cabinet_status", create_type=False
)
# Apply the same constructor/option to the other eight declarations in 0001.
# Retain enum_type.create(bind, checkfirst=True), names, labels, and downgrade.
```

Do not merely set `create_type=False` on generic `sa.Enum`; that is a PostgreSQL
native enum lifecycle option. In the local SQLite rehearsal, the proposed native
type still compiled to the compatible non-native column representation. Existing
databases already beyond `0001` do not reexecute this revision. No new revision,
stamp, enum-label rename, table replacement, or historical data rewrite is needed
for this enum lifecycle fix. Approval is required before editing the repository
historical migration.

**Fixing only `0001` does not make fresh PostgreSQL bootstrap pass.** Temporary-copy
rehearsals exposed further historical failures:

| Revision | Verified cause | Proposed follow-up, requiring approval |
|---|---|---|
| `20260414_0003` | `registration_qr_token_status` is explicitly created, then recreated by its new table; actual duplicate-type failure after the `0001` candidate. | Same native enum lifecycle fix for this declaration. |
| `20260511_0005` | PostgreSQL renames `customer` to `user`, then executes `WHERE role = 'customer'`; the removed label is invalid even with no rows. | Execute the row-value UPDATE only on non-PostgreSQL databases; native enum rename already transforms PostgreSQL values. Review downgrade ordering separately. |
| `20260511_0006` | Source has the same explicit-create plus create-table pattern for `idempotency_key_status`. Not separately reproduced in isolation; later rehearsals included its candidate fix. | Same enum lifecycle fix; add an explicit reproduction test in the approved repair. |
| `20260512_0007` | `CASE` resolves to text, assigned to native `wallet_transaction_direction`; actual PostgreSQL datatype mismatch. | Cast the PostgreSQL CASE result/branches to the existing enum; retain SQLite SQL and existing mappings. |
| `20260914_0011` | Recreates `fk_wallet_transactions_user_id_users`, already created by `0007`; actual duplicate-constraint failure. Source also repeats the session FK. | Inspect existing constraints and create only missing, equivalent FKs; reject conflicting definitions. Review downgrade ownership rather than dropping predecessor-owned constraints. |

An additive migration after `0018` cannot repair failures occurring before that
revision is reachable. Do not work around these errors with manual stamping,
`AUTO_CREATE_TABLES`, dropping types, deleting constraints, or replacing a real
database. The smallest *complete* repair scope remains subject to a passing full
chain: the last scratch candidate stopped at `0011`; later fresh-bootstrap
behavior is unverified. No destructive downgrade was run in Task 7A.

Rehearsal evidence, retained locally in `/private/tmp/vending-task7a-yqf5f5cv/`:

| Temporary migration variant | PostgreSQL 17 fresh upgrade | SQLite fresh upgrade + repeat |
|---|---|---|
| Original repository migrations | FAIL at `0001`, duplicate `cabinet_status` | PASS to `0018`, PASS repeat |
| `0001` enum candidate only | FAIL at `0003`, duplicate registration enum | PASS, PASS |
| Enum candidates in `0001`, `0003`, `0006` | FAIL at `0005`, renamed role label | PASS, PASS |
| Above + PostgreSQL `0005` UPDATE guard | FAIL at `0007`, direction enum cast | PASS, PASS |
| Above + PostgreSQL `0007` casts | FAIL at `0011`, duplicate wallet user FK | PASS, PASS |

The first row was repeated in the successive isolated runs. Logs live in the root,
`followup/`, `complete-proposal/`, and `final-proposal/` directories. Every private
PostgreSQL cluster was stopped successfully; it had no TCP listener and used a
private Unix socket. These are proposal experiments, **not** an applied or fully
validated migration repair. Populated PostgreSQL upgrade/downgrade compatibility
must be tested after approval; successful earlier debt-delta tests do not prove
the entire historical chain.

## 2. Terms acceptance audit and activation requirements

The current API contract is:

- Public `GET /api/v1/terms/current`: version, nullable document URL/hash, and
  whether purchase acceptance is required.
- Authenticated `GET /api/v1/terms/acceptance` and `POST /api/v1/terms/acceptance`
  with `{"terms_version":"<current approved version>"}`.
- Registration accepts an optional `terms_version`; new Flutter registration
  uses an explicit checkbox. Existing users have a separate consent screen.
- Acceptance records contain user/version, server-generated acceptance timestamp,
  configured SHA-256, source, and available request IP/user-agent/request ID.
  `(user_id, terms_version)` is unique; repeat acceptance preserves the original
  audit row. Existing users must accept the current version before purchasing
  when the flag is on. Login, Wallet, top-up, and repayment remain accessible.

Verified limitations in `TermsAcceptanceService` and Flutter `TermsConsent`:

1. Eligibility checks **version only**. Changing document bytes/hash under the
   same version does not invalidate old consent. An existing row with a null hash
   is not upgraded when the hash is later configured. Use a **new approved version**
   for the first approved document if this version has prior placeholder consent;
   do not backfill or reinterpret historical acceptance. Never reuse a version
   for changed content.
2. The API permits acceptance with absent URL/hash. The readiness CLI is an
   operational gate, not an enforced API/legal approval gate. Restrict activation
   operationally until the approved artifact is installed and verified.
3. Flutter shows a selectable URL, not an embedded document or clickable document
   viewer. When absent, it shows an unavailable-document message but still has a
   checkbox. Confirm that the actual approved document is accessible and readable
   on the test phone before consent; review whether this presentation is legally
   adequate. Do not assume a checkbox proves that content was displayed/read.
4. Acceptance IP comes from `request.client.host`; reverse-proxy forwarding/trust
   and retention policy require deployment review. No client-supplied acceptance
   timestamp is trusted.

Required operator/legal deliverable: an approved immutable document, approved
version, public HTTPS content URL, SHA-256 of the exact approved bytes, effective
date, language/accessibility decision, and recorded legal/operations approval
reference. Responsible reviewers must address partial payment, repayment priority,
purchase restrictions, collectible write-off, notifications, and audit/privacy
policy. This list is a review checklist, **not legal text or legal approval**.

After the operator supplies real values, verify hosted bytes from a new private
evidence directory; do not generate a document or approval reference:

```bash
umask 077
read -r -p 'Approved terms HTTPS URL: ' APPROVED_TERMS_URL
read -r -p 'Approved SHA-256: ' APPROVED_TERMS_SHA256
TERMS_EVIDENCE_DIR="$(mktemp -d)"
curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
  "$APPROVED_TERMS_URL" -o "$TERMS_EVIDENCE_DIR/hosted-terms"
python3 - "$TERMS_EVIDENCE_DIR/hosted-terms" "$APPROVED_TERMS_SHA256" <<'PY'
import hashlib, pathlib, sys
actual = hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest()
assert actual.lower() == sys.argv[2].lower(), 'Hosted terms hash mismatch'
print('Hosted bytes match the supplied approved hash')
PY
```

The backend current-terms response, configured approved file, and hosted bytes
must all match. The audit found configured version `2026-10-v1`, **no** document
URL/hash, and no supplied approval. That version string is not legal approval.

## 3. Deployment configuration and release gates

Repository Alembic head is `20261016_0018`: `0015 -> 0016` debt foundation,
`0017` collectible write-off/repayment ledger, `0018` partial payment status.
Task 6/7A add no revisions. No existing deployment database revision was queried
in Task 7A; verify it against the intended host/database before deployment.

Read-only local settings inspection found both debt flags **false**, reminders
`[1,3,7]`, write-off `30`, minimum unlock balance `50000`,
`AUTO_CREATE_TABLES=false`, `AUTO_PAY_ON_FINALIZE=true`, and `DEBUG=true`.
These are local settings, not proof of any running container/remote host state.

| Surface | Required deployment review |
|---|---|
| `docker-compose.yml` | Explicit SQLite volume URL and one API worker via entrypoint. Debt/terms/minimum/scheduler settings are **not forwarded** into the API environment. Host `.env` interpolation alone does not inject them. Prepare a separately approved deployment override; none was added here. |
| Docker entrypoint | Automatically runs `alembic upgrade head` before API startup. A restart/redeployment may migrate the DB; backup and rehearsal must precede it. `/health` does not validate revision, terms, finances, or hardware. |
| Native backend launcher | Prefers `.venv`, then `.venv313`; settings load root `.env`, then `backend/.env`, with process environment taking priority. Default SQLite URL is relative to the working directory. Use the explicit intended database URL. No automatic migration in this launcher. |
| Pi launcher/config | Prefers the same virtualenv order; loads `edge/pi_gateway/.env` without overriding existing process env. Confirm staging Backend URL, cabinet/device credentials, camera/shelf/UART mapping, and persistent absolute queue/ledger paths. Do not change calibration or firmware. |
| Debt systemd templates | Placeholder user/root paths; job fixes `.venv313`, while API may use `.venv`. Resolve this mismatch before installation. Timer is `09:00 Asia/Ho_Chi_Minh`, `Persistent=true`; both flags are needed for processing. A host job must target the same DB as the API, including container-volume paths/permissions. |
| WebSocket topology | Exactly one API worker **and one API instance**. In-process subscription registries are not shared across replicas. Redis caching is not a broadcast broker; REST recovery does not replace correct fan-out. |
| Security and money | `DEBUG=false`, non-placeholder secrets, TLS, cabinet-bound device auth, legacy shared auth off. Existing top-up endpoint explicitly implements **mock/internal credit**, not a verified external payment-provider receipt. Production funding controls require separate approval/review. |

Approved scheduler semantics remain: complete 24-hour periods from `due_at`, else
`created_at`; reminders at days 1/3/7, catch-up before write-off only; write-off at
`max(anchor + 30 days, write_off_at when provided)`; preserve actual
`written_off_at`. Written-off debt remains collectible and blocks new purchases.
Logical reminder rows are durable/idempotent; logs are best effort after commit,
and no real email/push delivery is implemented. Keep the timer uninstalled or
disabled and `DEBT_PROCESSING_JOB_ENABLED=false` during physical checkout tests.

On the intended Linux host, these checks do not enable the timer:

```bash
systemctl is-enabled smart-vending-debt-processing.timer
systemctl is-active smart-vending-debt-processing.timer
systemctl is-active smart-vending-debt-processing.service
systemd-analyze calendar '*-*-* 09:00:00 Asia/Ho_Chi_Minh'
# Nonzero from is-enabled/is-active is expected for absent/disabled/inactive units.
```

Run the existing read-only configuration gate **inside the actual deployment
environment**, with the operator-supplied file/reference (no DB or URL access):

```bash
cd "$STAGING_ROOT/backend"
"$STAGING_PYTHON" -B -m app.cli.debt_readiness --workers 1 \
  --approved-terms-file "$APPROVED_TERMS_FILE" \
  --approval-reference "$TERMS_APPROVAL_REFERENCE"
```

A green configuration gate still requires actual schema revision, restore test,
hosted content, topology, funding controls, and physical approval. No approved
backup retention/off-host storage/RPO/RTO or running-host configuration was
provided; those remain operator decisions and unverified deployment evidence.

## 4. Backup and rollback plan — future approved maintenance only

First record the exact source/build artifact, dependency versions, image digest
if applicable, intended database URL (without exposing credentials), Alembic
revision, terms mapping, and effective non-secret flags. Back up uncommitted and
untracked source plus protected configuration; `git archive HEAD` alone omits the
current implementation. Preserve existing firmware changes independently. Store
backups encrypted/off-host with restricted access and an approved retention/RPO/RTO.

For a coordinated deployment snapshot: stop admission through the existing
operator-controlled maintenance method, finish/reconcile active sessions, verify
closed/locked hardware, then stop the approved Pi gateway and scheduler, wait for
in-flight Backend writes, and stop API writers. No application maintenance switch
was verified in source; do not assume one exists or repurpose user status.
Do not stop a moving lock or erase journals. Future host commands, after approval:

```bash
sudo systemctl stop smart-vending-debt-processing.timer
sudo systemctl stop smart-vending-debt-processing.service
# On Pi, after the safe-session checks:
sudo systemctl stop smart-vending-pi-gateway.service
# On a native Backend host (use its reviewed container procedure if Docker):
sudo systemctl stop smart-vending-backend.service
```

### PostgreSQL backup and disposable restore rehearsal

Use operator-configured libpq service/credential files, not passwords in command
arguments. `BACKUP_PG_SERVICE` identifies the intended source; the restore service
must identify a separately approved **disposable server**, never production.
Use compatible PostgreSQL client versions. Roles, grants, extensions and server
configuration also need DBA-managed backups; an application dump alone is not
a complete disaster-recovery plan.

```bash
umask 077
BACKUP_DIR="$(mktemp -d)"
PGSERVICE="$BACKUP_PG_SERVICE" pg_dump --format=custom --file="$BACKUP_DIR/backend.dump"
pg_restore --list "$BACKUP_DIR/backend.dump" > "$BACKUP_DIR/backend.contents"
RESTORE_DB="debt_restore_$(date -u +%Y%m%d%H%M%S)"
PGSERVICE="$RESTORE_PG_SERVICE" createdb "$RESTORE_DB"
pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
  --dbname="service=$RESTORE_PG_SERVICE dbname=$RESTORE_DB" "$BACKUP_DIR/backend.dump"
PGSERVICE="$RESTORE_PG_SERVICE" PGDATABASE="$RESTORE_DB" \
  psql -X -v ON_ERROR_STOP=1 -c 'SELECT version_num FROM alembic_version;'
```

The rehearsal suppresses original owners/grants for the disposable environment;
production recovery must restore reviewed roles/grants too. Validate financial
and FK consistency on the restored copy, and start only a hardware-disconnected
copy of the compatible application with debt/job flags false. Never test a
restore over the source database. No backup/restore was performed on real data here.

### SQLite and Pi stores

Use SQLite's backup API, not a single live `.db` copy that may omit WAL contents.
With writers quiesced, run this once for the Backend file and once per **distinct**
Pi database (`PI_QUEUE_DB_PATH`, `EVENT_LEDGER_DB_PATH`). Resolve relative Pi paths
against `edge/pi_gateway`, the launcher working directory. They may share a file;
atomic checkout requires the configured shared-store arrangement. Preserve all
other existing recovery/configuration artifacts alongside the store snapshot.

```bash
# SOURCE_SQLITE_FILE: reviewed absolute existing DB path.
# BACKUP_SQLITE_FILE: new absolute file in restricted backup storage.
python3 - "$SOURCE_SQLITE_FILE" "$BACKUP_SQLITE_FILE" <<'PY'
import os, pathlib, sqlite3, sys
source = pathlib.Path(sys.argv[1]).resolve(strict=True)
target = pathlib.Path(sys.argv[2]).absolute()
fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.close(fd)  # Refuse any existing target; never overwrite a database.
with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as src:
    with sqlite3.connect(target) as dst:
        src.backup(dst)
        assert dst.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not dst.execute('PRAGMA foreign_key_check').fetchall()
print('Backup and integrity/FK checks passed')
PY
```

Rehearse recovery by backing up that snapshot to another new disposable file,
verifying revision/data, and starting a disconnected application against it.
Record hashes and prove restorability; successful backup creation is insufficient.
Never point a rehearsal Pi at the physical cabinet or production Backend.

### Rollback decision

- Prefer a compatible application rollback/forward fix while retaining `0018`
  and all ledger/debt/terms/reminder data. Do **not** downgrade a populated debt
  database; existing downgrade guards intentionally refuse unsafe cases.
- Do not roll back to code that ignores debts or permits full-order retry of a
  debt-backed order. Preserve original final IDs, idempotency keys and responses,
  inventory movements, repayment allocations, and Pi event/queue identities.
- Switching settlement off is not a full rollback: it stops automatic repayment
  and changes debt/consent purchase gating. Keep admission suspended and choose a
  reviewed collection/recovery policy if debts already exist. Keep scheduler off.
- Restore a predeployment database only if no later financial activity exists,
  or after an approved reconciliation/replay plan accounts for every later
  operation. Never restore a stale DB and let existing Pi queues retry blindly.
  Backend and Pi evidence must be reconciled as one recovery boundary.
- Docker startup reruns migrations; verify the rollback artifact's entrypoint and
  schema compatibility before restarting. Do not delete volumes or reset source.

## 5. Physical E2E runbook — NOT AUTHORIZED TO EXECUTE YET

All following mutations/startups are **future instructions**, conditional on
explicit physical-test approval, approved terms, reviewed staging configuration,
backups/restore proof, a responsible operator, and an isolated cabinet/database.
No production credentials, catalog edits, seeding/reset scripts, firmware flashing,
sensor tare/calibration changes, hand-crafted SESSION_FINAL, or Pi debug `unlock`
or `finalize` commands are part of this plan. Keep Pocky **54 ± 5 g**.

Use Bash, curl, jq, Python, Flutter, and the target host's existing reviewed
systemd units. Set these to actual operator-reviewed staging values; do not use
placeholder URLs/IDs. Each host needs its own correct checkout/Python path.

```bash
umask 077
read -r -p 'Staging checkout absolute path: ' STAGING_ROOT
read -r -p 'Staging Python absolute path: ' STAGING_PYTHON
read -r -s -p 'Approved staging database URL (Backend host only): ' STAGING_DATABASE_URL
printf '\n'
read -r -p 'Staging origin, without /api/v1: ' STAGING_ORIGIN
STAGING_API="${STAGING_ORIGIN%/}/api/v1"
read -r -p 'Staging cabinet code: ' STAGING_CABINET_CODE
read -r -p 'Staging device code: ' STAGING_DEVICE_CODE
read -r -s -p 'Staging device key: ' STAGING_DEVICE_KEY
printf '\n'
E2E_EVIDENCE_DIR="$(mktemp -d)"
```

### A. Start Backend, existing ESP32 firmware, Pi, and Flutter

1. On the Backend host, confirm the deployment points to the approved staging
   DB, has approved terms, `AUTO_CREATE_TABLES=false`, one worker/instance, safe
   auth/secrets, and the approved minimum (currently **50,000 VND**).
   Initial smoke startup must have both debt flags false. Migration commands below
   are future approved staging operations; PostgreSQL fresh setup is blocked
   until the historical repair passes review/rehearsal. Never silently stamp it.

   ```bash
   cd "$STAGING_ROOT/backend"
   "$STAGING_PYTHON" -B -m alembic heads
   DATABASE_URL="$STAGING_DATABASE_URL" "$STAGING_PYTHON" -B -m alembic current
   # Only after approved staging backup/rehearsal and explicit migration approval:
   DATABASE_URL="$STAGING_DATABASE_URL" "$STAGING_PYTHON" -B -m alembic upgrade head
   sudo systemctl start smart-vending-backend.service
   systemctl status smart-vending-backend.service --no-pager
   curl -fsS "${STAGING_ORIGIN%/}/health"
   curl -fsS "$STAGING_API/terms/current" | jq .
   ```

   The installed service/container must independently resolve to that same
   reviewed database URL; the caller's shell variable is **not** inherited by a
   systemd service. Do not start it until that identity is confirmed. Do not
   distribute the Backend database credential to the Pi or phone.

2. Operator verifies wiring/stock/door safety, then powers the existing ESP32
   using the cabinet's approved procedure. Do not flash/erase or run a second
   UART monitor. The Pi gateway must be the sole serial-port owner. Start its
   reviewed service **on the Pi** only after checking its staging credentials,
   persistent queue/ledger paths and existing sensor/camera configuration:

   ```bash
   sudo systemctl start smart-vending-pi-gateway.service
   systemctl status smart-vending-pi-gateway.service --no-pager
   journalctl -u smart-vending-pi-gateway.service -n 150 --no-pager
   curl -fsS "$STAGING_API/device/inventory?include_weight_calibration=true" \
     -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY" \
     | tee "$E2E_EVIDENCE_DIR/inventory-start.json" | jq .
   ```

   Confirm actual UART connection and fresh independent shelf weight/camera
   readiness, closed door/confirmed lock, no active/recovering checkout, and correct
   catalog/physical stock. Existing ESP32 documentation gives the ready example
   `MC-38 ready | GPIO=5 | raw=0 | door=closed | lock=locked | session=idle`;
   the Pi's parsed status and current safety evidence are the test authority.
   Failure to reach readiness is a STOP, not permission to bypass a sensor.

3. On the Flutter development host, explicitly target staging rather than the
   compiled LAN default:

   ```bash
   cd "$STAGING_ROOT/mobile"
   flutter devices
   read -r -p 'Approved Flutter device ID: ' STAGING_FLUTTER_DEVICE_ID
   flutter run -d "$STAGING_FLUTTER_DEVICE_ID" \
     --dart-define="BASE_URL=$STAGING_ORIGIN" --dart-define=API_PREFIX=/api/v1
   ```

   Verify login, Wallet, cart and flags-off legacy behavior. Before B–H, a
   **separately approved staging-only enablement** must make
   `DEBT_SETTLEMENT_ENABLED=true` effective in that Backend process; keep
   `DEBT_PROCESSING_JOB_ENABLED=false` and timer inactive. No enablement/configuration
   command is executed or authorized by Task 7A. Confirm `/terms/current` and
   `/debts/summary` reflect the intended mode. Without that approval, stop at smoke
   preparation and do not claim partial-payment physical coverage.

### B. Consent and controlled test identities

Use separate new test customers for full, partial, and abnormal checkouts, each
with a zero initial wallet/no debts or orders. Registration and login occur in
Flutter; no direct DB balance manipulation. Verify the registration checkbox and
current approved document/version. For an existing unaccepted test customer,
login/Wallet must work, purchase must fail with `TERMS_ACCEPTANCE_REQUIRED`, and
Pi must not receive an unlock authorization. Accept in Flutter, then check:

```bash
read -r -p 'Current scenario customer UUID: ' STAGING_USER_ID
read -r -s -p 'Current scenario customer access token: ' STAGING_ACCESS_TOKEN
printf '\n'
customer_get() {
  curl -fsS "$STAGING_API/$1" -H "Authorization: Bearer $STAGING_ACCESS_TOKEN"
}
customer_get terms/acceptance | jq .
customer_get debts/summary | jq .
customer_get "wallets/users/$STAGING_USER_ID" | jq .
```

### C. Stable top-up request preparation

Use this for **each new intended top-up**; preserve the resulting request file and
key. After a timeout, retry the existing file/key; never rerun the preparation
step for the same intended credit. These are internal mock credits for test funds.

```bash
read -r -p 'New intended top-up, whole VND: ' TOPUP_AMOUNT
TOPUP_KEY="physical-e2e-$(python3 -c 'from uuid import uuid4; print(uuid4())')"
TOPUP_REQUEST="$E2E_EVIDENCE_DIR/$TOPUP_KEY.json"
python3 - "$TOPUP_AMOUNT" "$TOPUP_REQUEST" <<'PY'
import json, pathlib, sys
assert sys.argv[1].isdigit() and int(sys.argv[1]) > 0
pathlib.Path(sys.argv[2]).write_text(json.dumps({'amount': sys.argv[1]}))
PY
printf '%s\n' "$TOPUP_KEY" > "$E2E_EVIDENCE_DIR/$TOPUP_KEY.key"
submit_topup() {
  curl --fail-with-body --silent --show-error --max-time 30 \
    "$STAGING_API/wallets/users/$STAGING_USER_ID/topup" \
    -H "Authorization: Bearer $STAGING_ACCESS_TOKEN" \
    -H "Idempotency-Key: $TOPUP_KEY" -H 'Content-Type: application/json' \
    --data-binary "@$TOPUP_REQUEST"
}
submit_topup | tee "$E2E_EVIDENCE_DIR/$TOPUP_KEY.first-response.json" | jq .
# A deliberate replay uses this exact same function, user, file and key:
submit_topup | tee "$E2E_EVIDENCE_DIR/$TOPUP_KEY.replay-response.json" | jq .
```

Compare `transaction.id` across both responses and the ledger; it must be the same.
Do not interpret response replay balances as a fresh wallet snapshot; GET summary
and wallet after recovery. Token refresh is allowed; request identity/body remain
unchanged. Keep credentials out of evidence bundles.

### D. Full-wallet successful purchase

With the full-payment customer, use C to top up **100,000 VND**. Verify wallet
100,000, no debt, accepted terms, eligible. Scan the real staging QR in Flutter;
open normally, pick/return actual products totalling **60,000 VND**, close normally.
Choose products using the actual inventory response; do not assume fixture SKUs,
prices, or sufficient physical quantity. If that total is unavailable, arrange
approved staging stock before the test and record the verified catalog.

Capture the real session UUID from the app/response/logs (never construct one):

```bash
read -r -p 'Observed scenario session UUID: ' STAGING_SESSION_ID
customer_get "sessions/$STAGING_SESSION_ID/lifecycle" \
  | tee "$E2E_EVIDENCE_DIR/$STAGING_SESSION_ID.lifecycle.json" | jq .
curl -fsS "$STAGING_API/sessions/$STAGING_SESSION_ID/session-final" \
  -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY" \
  | tee "$E2E_EVIDENCE_DIR/$STAGING_SESSION_ID.ack.json" | jq .
customer_get debts/summary | jq .
```

Expected: total/charged 60,000, debt original/remaining 0, payment `paid`, settlement
`FULLY_PAID`, wallet 40,000, no debt, one purchase capture and one inventory movement
per sold product. Pi logs `SESSION_READY` only after safe door/lock and completed
settlement ACK. Wallet 40,000 does not meet the current next-unlock minimum.

### E. Partial purchase, debt and blocked subsequent QR

Switch to the independent partial-payment customer. Top up **50,000 VND** using C,
accept terms, scan QR and shop for a verified **60,000 VND** cart. Pick and return
products to verify realtime quantities/types and the authoritative 10,000 shortfall
banner. Close normally. Repeat D's lifecycle/ACK capture with this actual session ID.

Expected: charged 50,000, original/remaining debt 10,000, wallet 0, payment
`partially_paid`, settlement `SETTLED_WITH_DEBT`, ACK `COMPLETED`. This ACK confirms
checkout settlement, **not full payment**. Pi can release its gate without waiting
for repayment only after its independent safe door/lock checks. Flutter must show
the partial receipt and Vietnamese debt warning, with top-up instead of legacy
full-order retry.

Scan the same physical QR again, and independently verify structured authorization:

```bash
jq -n --arg cabinet "$STAGING_CABINET_CODE" '{cabinet_code:$cabinet}' \
  > "$E2E_EVIDENCE_DIR/blocked-unlock-request.json"
curl -sS -w '\nHTTP %{http_code}\n' "$STAGING_API/sessions/request-unlock" \
  -H "Authorization: Bearer $STAGING_ACCESS_TOKEN" -H 'Content-Type: application/json' \
  --data-binary "@$E2E_EVIDENCE_DIR/blocked-unlock-request.json"
curl -fsS "$STAGING_API/device/pending-unlock" \
  -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY"
customer_get debts/summary | jq .
```

With no other customer's session at this cabinet, expect HTTP 409
`OUTSTANDING_DEBT`, debt 10,000, wallet 0, minimum 50,000, required top-up **60,000**,
no unlockable pending authorization, and **no UART UNLOCK**. Check backend errors
and Pi logs; an app message alone does not prove the guard worked.

### F. Automatic repayment and eligibility restoration

For the debtor from E, top up **50,000 VND**, replay the identical key using C.
Expect one TOPUP credit, one aggregate DEBT_REPAYMENT debit of 10,000, one matching
allocation, debt PAID, wallet **40,000**, order `paid`. Query:

```bash
customer_get debts | jq .
customer_get debts/repayments | jq .
customer_get debts/summary | jq .
customer_get "sessions/$STAGING_SESSION_ID/lifecycle" | jq .
```

Original receipt remains total 60,000, charged 50,000, original debt 10,000 and
checkout-time `wallet_balance_after=0`; current remaining becomes 0 and payment
becomes `paid`. Flutter must refresh wallet, debts and receipt. At the current
50,000 threshold this user is **still ineligible**, requiring **10,000** more.
Top up that 10,000 with a **new** intended key, then expect wallet 50,000, required
top-up 0 and eligible. Scan QR normally and verify the actual next authorization
and safe unlock; finish that session normally rather than leaving an active gate.

The optional original threshold journey (debt 10,000, wallet 0, minimum **20,000**:
required 30,000 -> top-up 10,000 -> required 20,000 -> top-up 20,000 -> eligible)
needs a separately approved staging threshold and independent scenario. Do not
change the existing minimum silently. Zero-capture/full-debt coverage similarly
requires an approved staging admission setup; do not bypass the unlock guard to
force a zero-wallet physical session.

### G. Door/lock errors and REVIEW_REQUIRED

Use a separate funded customer/cabinet test run. Record the wallet/ledger/debt and
stock baseline. Test only operator-approved fault procedures: an already-open door
must reject unlock; a normally opened door held open beyond configured warning/
stuck-open deadlines must not settle; missing lock confirmation or unresolved
reconciliation must retain review/pending status. Do not force a lock, spoof UART,
inject event evidence, disconnect safety wiring, or change safety timeouts.
Do not assume a physical fault can be induced safely without the operator's
specific procedure. If unavailable, record that scenario as **not executed**.

```bash
# On Pi; inspect, do not send unlock/finalize/debug UART commands:
journalctl -u smart-vending-pi-gateway.service --since '-10 minutes' --no-pager
# Backend/customer terminal, using the actual abnormal session:
customer_get "sessions/$STAGING_SESSION_ID/lifecycle" | jq .
curl -fsS "$STAGING_API/sessions/$STAGING_SESSION_ID/session-final" \
  -H "X-Device-Code: $STAGING_DEVICE_CODE" -H "X-Device-Key: $STAGING_DEVICE_KEY" | jq .
customer_get debts | jq .
```

Expect no completed settlement ACK, no purchase charge/debt and no unsafe gate
release for unresolved/`REVIEW_REQUIRED` sessions. A stuck-open flow may remain
unresolved until normal closure rather than immediately returning a final review;
neither state is payment success. Retain immutable evidence for approved manual
review; do not clear the gate/database to continue tests.

### H. Network, process restart and idempotent recovery

Perform separate runs to identify each failure boundary. In every run record the
session/final event IDs, original payload hash, order/debit/debt IDs, stock changes,
top-up key and repayment allocation IDs before and after recovery.

1. **Backend outage:** after normal safe physical closure, stop the staging API
   while the Pi holds pending final delivery, then start it. These commands use
   the existing native service; Docker needs its separately reviewed lifecycle
   because startup runs migrations.

   ```bash
   sudo systemctl stop smart-vending-backend.service
   # Observe Pi's retained durable final and blocked checkout gate.
   sudo systemctl start smart-vending-backend.service
   journalctl -u smart-vending-backend.service --since '-10 minutes' --no-pager
   ```

2. **Pi process restart:** after closure with unacknowledged durable final, restart
   the gateway, never during lock movement. It must recover the same final/queue
   identity and obtain its authoritative ACK, not create another order/debit/debt.
   Also repeat after a completed Backend settlement whose HTTP response was lost.

   ```bash
   sudo systemctl restart smart-vending-pi-gateway.service
   journalctl -u smart-vending-pi-gateway.service --since '-10 minutes' --no-pager
   ```

3. **Pi-to-Backend network outage:** with local operator access, block only the
   reviewed staging HTTP destination on the Pi, then restore it. Future commands
   below require explicit fault-test approval and available Linux iptables. Do
   not block management access, disconnect UART/power, or alter persistent rules.

   ```bash
   read -r -p 'Staging Backend IPv4 address: ' STAGING_BACKEND_IP
   read -r -p 'Staging Backend HTTP port: ' STAGING_BACKEND_PORT
   sudo iptables -w -I OUTPUT -d "$STAGING_BACKEND_IP" -p tcp \
     --dport "$STAGING_BACKEND_PORT" -m comment --comment debt-e2e -j REJECT
   # Finish the approved normal-close/recovery observation; then remove EXACT rule:
   sudo iptables -w -D OUTPUT -d "$STAGING_BACKEND_IP" -p tcp \
     --dport "$STAGING_BACKEND_PORT" -m comment --comment debt-e2e -j REJECT
   ```

   Keep the removal command/operator console ready before insertion. Confirm
   restored connectivity and durable retries; never delete queue rows to recover.

4. **Flutter disconnect/restart:** turn on airplane mode after checkout, restore
   connectivity, then restart the app. Refresh Home/Wallet/order details. REST
   lifecycle, debt and acceptance must recover; a stale WebSocket frame cannot
   downgrade the receipt/version. Compare D's GETs and F's GETs to the UI.

5. **Interrupted top-up:** retain C's key/file, interrupt connectivity during the
   test request, then replay that exact request after recovery. A client timeout
   alone does not prove whether a commit occurred; read server/ledger evidence.
   Expect one credit/repayment/allocation, and the same returned transaction ID.
   No replacement key on retry. Deterministic commit-before-response and DB-failure
   boundaries are covered by disposable automated tests; physical timing is not
   proof of exercising a particular crash boundary.

6. **Reconciliation:** fetch owner-scoped wallet and its transaction pages and
   debts/repayments; use an authorized administrator for the read-only aggregate
   check. Inspect all pages where totals exceed the limit.

   ```bash
   customer_get "wallets/users/$STAGING_USER_ID" \
     > "$E2E_EVIDENCE_DIR/current-wallet.json"
   STAGING_WALLET_ID="$(jq -r '.id' "$E2E_EVIDENCE_DIR/current-wallet.json")"
   customer_get "wallets/$STAGING_WALLET_ID/transactions?limit=100&offset=0" | jq .
   read -r -s -p 'Staging admin access token: ' STAGING_ADMIN_TOKEN
   printf '\n'
   curl -fsS "$STAGING_API/wallets/admin/reconciliation" \
     -H "Authorization: Bearer $STAGING_ADMIN_TOKEN" | jq .
   ```

   Require zero wallet mismatches plus: original capture + original debt = total;
   remaining debt + sum(allocations) = original debt; allocations match aggregate
   repayment debit/TOPUP; no zero-value capture; no duplicate orders, captures,
   debts, final event IDs or stock movements. The wallet admin check alone only
   compares cached balance with latest ledger balance, so it does not prove every
   cross-table invariant. Review scoped DB evidence on an approved read-only
   snapshot when REST alone cannot establish inventory/finalization identity.

### I. Exit and evidence

Record each scenario's actual execution/result, IDs, amounts, lifecycle revision,
door/lock evidence and service versions; mark unsupported/unperformed faults
explicitly. Confirm normal closed/locked hardware, no unresolved checkout or
pending delivery, no test firewall rule, no active test sessions, and scheduler
disabled. Outstanding review/debt evidence must be retained for resolution.
Return the staging feature flag to its separately approved post-test state only
after financial reconciliation; never treat turning it off as debt forgiveness.
No production activation follows automatically from a successful physical run.

## 6. GO/NO-GO checklist and evidence limits

- [ ] Approve and implement the minimal historical bootstrap repair scope;
  fresh and populated PostgreSQL rehearsals pass to `0018`, including constraints
  and retained financial history. SQLite compatibility and guarded rollback pass.
- [ ] Approved immutable terms document/version/URL/hash and approval reference
  exist; version mapping and any existing placeholder acceptances are resolved
  without modifying historical consent. Actual phone can access the document.
- [ ] Effective deployment config is reviewed inside the actual process/container;
  production DEBUG/secrets/auth/TLS/funding controls and the minimum are approved.
- [ ] One API worker/instance; reviewed DB identity/head; container/job path and
  virtualenv differences resolved. Timers remain off until separately approved.
- [ ] Backup plus disposable restore proof, protected source/config snapshot,
  recovery ownership, off-host retention/RPO/RTO, and debt-compatible rollback exist.
- [ ] Physical-test approval, staging cabinet/accounts/stock, operator and safe
  fault procedures exist. Execute A–I and retain reconciled evidence.
- [ ] Full automated validation after the approved repair is green; unsupported
  environments/skips are acknowledged; no double capture/debt/replay anomalies.
- [ ] Separate approval for production feature activation and later scheduler
  enablement; default repository flags remain false.

Task 6 baseline evidence is **1,170 Backend/Pi passed, 1 skipped** (opt-in host
benchmark), standalone **82 Flutter passed, 1 skipped** (live-harness test), with
the real Flutter/Backend/Pi integration test separately passed in the combined
suite, and Flutter analyze clean. See `debt-operations-readiness.md` for retained
logs and scope. Those results exclude a successful PostgreSQL fresh bootstrap.
Task 7A did not rerun the unchanged application regression suites or perform
physical tests. Its additional checks were read-only source/config/revision audit,
temporary-copy PostgreSQL/SQLite bootstrap experiments and documentation checks.
No production deployment, backup restoration, legal adequacy, live topology or
physical behavior is certified by these automated results.

**Approval requested next:** historical migration repair and its dedicated
disposable validation. Physical E2E and production/scheduler activation remain
separate approval gates. Task 7A stops here.
