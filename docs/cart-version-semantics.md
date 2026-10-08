# Authoritative checkout versions and UI projection revisions

The real session `81514a6d-d8b9-40fc-a7b5-807e34c21af8` reached physical close,
lock confirmation, stable final weight and FAST_FINAL. Its final received HTTP 200
but a durable REVIEW_REQUIRED receipt with `reason=cart_version_conflict`.
HTTP success acknowledges that receipt; it does not mean payment completed.

The old comparison mixed two version domains:

- `SessionCart.cart_version` advanced for a changed fallback telemetry projection
  and once for each completed CONFIRMED interaction group. An initial empty
  telemetry snapshot plus two interactions therefore produced UI revision 3.
- Pi SESSION_FINAL `cart_version` counts unique CONFIRMED interaction groups from
  its durable Ledger. The same session therefore submitted authoritative version 2.
- Backend compared 2 with 3 and rejected a physically valid checkout without debit.

## Chosen design: derive the authoritative version from durable events

No new database column or migration is required. The existing cart response,
WebSocket and lifecycle `cart_version` continue to be monotonic UI projection
revisions, with the same wire/API behavior used by Flutter stale-update protection.
The SESSION_FINAL field is explicitly documented as an authoritative interaction
version. These domains are deliberately separate.

After validating the exact contiguous sequence and event-ID list, finalization
counts durable CONFIRMED PRODUCT_INTERACTION groups under the existing transaction
lock. A standalone event counts once; a group counts once only after every SKU
child in its bundle map is present. A single-SKU group also counts once. Pending
bundle children count zero. An incomplete group cannot finalize even if the
submitted sequence list under-reports its missing children: it receives
AWAITING_EVENTS / missing_interaction_group. Normal missing sequences retain
AWAITING_EVENTS / missing_interaction_sequence. Extra/conflicting sequences remain
REVIEW_REQUIRED / interaction_stream_conflict. Duplicate retries count zero.
PICKUP and RETURN each advance one authoritative version per committed group.

Pi authoritative version must equal Backend authoritative version. A stale final
or one that submits the UI projection revision still produces REVIEW_REQUIRED /
cart_version_conflict and no order/payment. Final items must also equal the
Backend cart built from CONFIRMED events. Telemetry-only cart items cannot be paid.

## Fallback and transaction safeguards

Fallback telemetry still persists immutable snapshots, updates the UI before
product evidence exists, and supports reconnect/WebSocket freshness. The first
CONFIRMED cart mutation replaces fallback quantities/prices rather than adding
commerce quantities onto an earlier fallback projection. Its UI revision increases
from the existing revision, so Flutter does not discard the takeover as stale.

Once cart source is pi_event, conflicting delayed telemetry remains rejected with
HTTP 409; matching fallback is saved for audit without mutating/broadcasting the
cart or advancing either version. The cart service also guards direct fallback
writes. Telemetry shares the session lock with product/final writers. A no-op
UPDATE reserves SQLite's writer before reading cart source, since SQLite ignores
FOR UPDATE. It preserves the session's lifecycle version and updated_at. This
prevents a concurrent delayed snapshot from observing stale fallback ownership
and overwriting a committed event cart.

Physical close and lock proof, final identity/evidence immutability, item equality,
sequence/ID checks, AWAITING_EVENTS, REVIEW_REQUIRED and the atomic financial
transaction remain in place. Firmware, calibration, Sensor Fusion thresholds and
FAST_FINAL physical rules are unchanged. Pi production code and Flutter code/wire
contracts are unchanged.

## Historical failed session

No production database, wallet or failed-session record was modified.
`81514a6d-d8b9-40fc-a7b5-807e34c21af8` remains REVIEW_REQUIRED. Retrying an already
terminal final returns its original immutable receipt before recomputing versions.
Do not delete/rewrite its final or audit record; use a new session for acceptance.
The regression test for historical failure uses an isolated synthetic session.

## Files

- `backend/app/services/session_cart_service.py`: derived authoritative version,
  fallback takeover/guard, authoritative-only response for payment validation.
- `backend/app/services/session_finalization_service.py`: authoritative comparison,
  incomplete-group barrier, version diagnostics.
- `backend/app/api/v1/endpoints/device_telemetry.py`: SQLite writer reservation.
- `backend/app/models/session_cart.py`: projection-revision documentation.
- `backend/app/schemas/temp_cart_telemetry.py`: UI version field documentation.
- `backend/app/schemas/session_finalization.py`: authoritative version documentation.
- `backend/tests/test_authoritative_cart_version.py`: hardware ordering, bundles,
  idempotency, returns, missing/extra/stale assertions, historical immutable receipt,
  WebSocket/reconnect, actual Pi Ledger/Outbox final/ACK and concurrent fallback.
- This report and the link in `docs/door-close-checkout.md`.

## Validation

From the repository root:

```bash
DATABASE_URL=sqlite:////private/tmp/cart-version-targeted.db \
  .venv313/bin/python -m pytest -q backend/tests/test_authoritative_cart_version.py \
  backend/tests/test_cart_versions.py backend/tests/test_session_finalization.py \
  backend/tests/test_product_interaction_bundles.py backend/tests/test_product_interaction_events.py \
  backend/tests/test_cart_timestamp_ordering.py backend/tests/test_session_cart_realtime.py \
  backend/tests/test_realtime_latency.py backend/tests/test_device_events_sessions.py \
  backend/tests/test_redis_live_cache.py edge/pi_gateway/tests/test_checkout.py
DATABASE_URL=sqlite:////private/tmp/cart-version-regression.db \
  .venv313/bin/python -m pytest -q backend/tests edge/pi_gateway/tests
```

Flutter does not need rebuilding: the UI version API behavior is preserved and
covered by Backend WebSocket/reconnect regression tests. No firmware build/flash
or database migration is needed for this fix.

Results: **22 new regression cases passed**, **169 targeted tests passed**, and
the complete Backend/Pi suite reported **799 passed, 1 skipped** (opt-in timed
benchmark), comprising **291 Backend** and **508 Pi** passes. Whitespace checks
passed. Flutter tests were not rerun because its API behavior/code is unchanged.
The Pi integration test exercised real shared Ledger/Outbox storage, production
FAST_FINAL generation and HTTP receipt handling against Backend, with ADC/cameras
simulated. It is not a new real-cabinet measurement. The concurrency test used a
separate file-based SQLite database with overlapping product/fallback writers;
PostgreSQL locking was retained but no live PostgreSQL test was performed.

## Deployment and next hardware session

The fix executes on the Backend server. Updating only the Pi cannot fix a server
still running the old comparison. Finish active sessions and deploy on the Backend
host first (use its actual clone path):

```bash
cd /home/pi/Backend
git switch refactor/restructure-monorepo-v2
git pull --ff-only origin refactor/restructure-monorepo-v2
sudo systemctl restart smart-vending-backend.service
sudo journalctl -u smart-vending-backend.service -f -o cat
```

For a manually launched Backend, restart it with the existing launch command
instead of the systemd restart. On the Raspberry Pi, keeping the existing .env,
model, calibration and durable databases:

```bash
sudo systemctl stop smart-vending-pi-gateway.service
cd /home/pi/Backend
git switch refactor/restructure-monorepo-v2
git pull --ff-only origin refactor/restructure-monorepo-v2
git submodule update --init --recursive
sudo systemctl start smart-vending-pi-gateway.service
sudo journalctl -u smart-vending-pi-gateway.service -f -o cat
```

The submodule pointer is unchanged by this task. The update command only aligns a
Pi clone to the already-committed pointer; do not reflash the ESP32 for this fix.
No dependency changes are needed.

For a NEW safe session with initial empty telemetry and two authoritative groups,
expected logs include:

```text
Pi:
CHECKOUT_STAGE session=<new-id> stage=door_closed_detected ...
CHECKOUT_STAGE session=<new-id> stage=lock_confirmed ...
CHECKOUT_STAGE session=<new-id> stage=final_weight_stable ...
CHECKOUT_STAGE session=<new-id> stage=fast_final_decided ...
CHECKOUT_STAGE session=<new-id> stage=session_final_committed ...

Backend:
SESSION_FINAL_CART_VERSION session=<new-id> pi_authoritative=2 backend_authoritative=2 projection=3 groups_complete=True
SESSION_FINAL_ACK session=<new-id> final_event=<new-id>:final state=COMPLETED reason=None
SESSION_STATUS_BROADCAST session=<new-id> status=completed ... payment=paid

Pi, after receiving Backend COMPLETED ACK:
SESSION_READY session=<new-id> final_event=<new-id>:final
```

SESSION_FINAL HTTP 200 should contain `ack_state=COMPLETED` and `payment_status=paid`
when AUTO_PAY_ON_FINALIZE=true, items are nonempty and all existing checks pass.
The wallet debit/order must occur once even if the immutable final is retried.
Empty-cart completion produces no debit/order. Projection revision can vary with
the number of changed fallback snapshots; it is diagnostic and never the final
commerce comparator. Genuine unsafe evidence must still block payment.
