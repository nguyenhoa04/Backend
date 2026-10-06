# Pickup/return to Flutter TempCart: onset and version refinement

Branch: `refactor/restructure-monorepo-v2`. Existing uncommitted repository work was preserved. No deployment or Pi database migration was executed. No confidence thresholds were reduced.

## Audit and bottleneck

The previous implementation already started speculative AI from `observe_weight_change()`, before stable weight, when `VISION_BURST_FRAMES=1`. It already used one persistent `.eim` model, a fresh-frame fast path, bounded retry/tie-breaking, calibrated bundle fusion, confirmed-reference recovery, final reconciliation, an immutable EventLedger, a durable HTTP queue, immediate `wake()`, and a long-lived `httpx.Client`. Backend product events already committed and broadcast without waiting for Pi temp-cart telemetry. Flutter already reconnected, received snapshots, protected event-owned carts from telemetry, and normalized UTC timestamps.

Default old critical path: raw change → speculative AI parallel with weight settling → validation → ledger transaction → separate queue transaction → ledger queued marker → wake → persistent HTTP → Backend cart transaction → WebSocket → Flutter timestamp ordering. With a configured multi-frame normal burst, speculation was disabled and AI waited for settling. Invalid/stale speculative evidence fell back to fresh stable-frame inference.

The main loop also waited in a blocking UART `readline()` with a default 500 ms timeout before collecting AI futures and resampling quiet weight. It processed one line per iteration, followed by a 50 ms sleep. This made idle-UART wait and burst backlog part of the commerce path.

A measurable capture bottleneck existed under inference queue contention: the worker sampled `latest_sequence()` **after** waiting in the AI queue and then waited for another frame. A frame already captured after submission was unnecessarily discarded. Speculation identity and timeouts were implicit, Backend uniqueness depended on correlation IDs, and equal-second Flutter packets could roll a cart backward.

New critical path: `WeightOnset(onset_id)` → immediate AI in parallel with unchanged weight settling → `WeightSettled(onset_id)` → unchanged Sensor Fusion validations → durable ledger/outbox commit → immediate wake → pooled persistent HTTP → uniquely identified Backend event/cart transaction → integer-versioned WebSocket → Flutter version check. The compatible-evidence fast path approaches `max(Tweight, Tvision)`. Invalid or incompatible evidence still requires bounded fresh capture/retry.

## Changes and safety

- Frozen WeightOnset contains onset ID, shelf, initial direction, reference/raw delta, monotonic onset time, and Unix onset time. Detector owns one active onset per shelf; stable-window lag does not create another onset. Noise/nonfinite readings do not create onsets.
- WeightEvent remains the compatible public API; `WeightSettled` names the same evidence, with `weight_event_id`, `settled_at`, and onset identity/timestamps. Stable window, spread, settling time, min/max delta, and cooldown remain intact.
- AI starts from onset for one-frame and configured multi-frame bursts. Reuse still checks identity, shelf, direction, reference mass, confirmed inventory reference, age, and fresh capture. Wrong-onset evidence is rejected at fusion as well as during speculative reuse.
- Onsets remaining away from reference after `WEIGHT_ONSET_TIMEOUT_MS` persist `UNRESOLVED/WEIGHT_TIMEOUT`, without a guessed SKU or fabricated settled mass. Attempts back at reference may be discarded. A timed-out movement rebases only when stable, without emitting the same commerce delta again.
- Final capture waits while an onset is active or awaiting stable timeout recovery. A stable window alone cannot satisfy settled commerce evidence. Existing uncertainty policy still blocks finalization.
- There is one persistent model worker, with a bounded 128-job queue and nonblocking submission. Interaction inference has a finite frame/capture budget. Unfinished interaction futures expire as `AI_TIMEOUT`; late results cannot mutate cart. A hung native model cannot be forcibly cancelled through the existing runner; it can still occupy the sole model thread until process recovery.
- The existing serial connection now provides a buffered `read_available_line()` path. It reads only bytes already available, preserves split/CRLF lines, handles disconnect/backoff without sleeping in polling, and drains at most 64 lines before fusion/timers. The existing legacy blocking API remains. A reentrant lock also avoids the prior error-path close deadlock. The byte buffer has a corruption bound; complete FIFO frames are not coalesced or replaced. The [pySerial API](https://pyserial.readthedocs.io/en/latest/pyserial_api.html#serial.Serial.read) documents immediate return for requested available bytes.
- Pending vision state is persisted only when its serialized contents change. Faster polling cannot generate repeated SQLite writes for the same already-durable pending future; completed images, retries, status changes, and ACK/reference updates still persist. A recovery test verifies this across 20 unchanged polls and a completed image.
- LatestFrameBuffer is retained. Jobs record the frame sequence at submission and accept only newer frames whose capture timestamp is at/after submission. This removes an avoidable wait without a ring buffer. No physical ring-buffer benchmark was available; a ring was not introduced.
- Multi-frame interaction voting can stop after two identical, nonempty counts with sufficient confidence, no unknown labels, and valid shelf compatibility. Baseline/final voting keeps its configured frame count. A wrong-shelf return remains valid under fusion rules and uses the full configured vote when needed.
- Weight cannot identify SKU; AI cannot mutate cart. Only CONFIRMED fusion events affect the projection. Existing calibrated weight tolerance, independent evidence, bundle bounds, ambiguous-solution rejection, return underflow rejection, wrong-shelf return metadata, and final reconciliation remain covered.
- Onset ID propagates through worker/evidence/settled weight/fusion/ledger/outbox/Backend/trace, including reconciliation children. Commerce event ID remains immutable and distinct.

## Durable store and recovery

When `EVENT_LEDGER_DB_PATH` and `PI_QUEUE_DB_PATH` resolve to the same file, the gateway uses one SQLite `BEGIN IMMEDIATE` transaction to insert all immutable fusion children and their HTTP outbox rows, mark delivery ownership, and commit. TempCart is reduced after that commit, and the HTTP worker is immediately awakened. No network request runs inside this transaction. Projection state is rebuilt from ledger events rather than stored separately.

A small separate delivery receipt records the actual post-commit timestamp; this is diagnostic metadata, not a second commerce commit. A crash before its write may omit that latency stamp while the event and outbox remain durable. The transport reads the receipt into a header. This keeps post-commit timing out of immutable commerce evidence.

Existing two-file configurations continue working and are explicitly **not atomic**. A ledger CONFIRMED row starts pending; queue insertion transfers retry ownership; marking the ledger queued follows durable queue insertion. Startup replays pending rows across all sessions in ledger order, not just the current session. Crash before enqueue: replay regenerates it. Crash after enqueue/before marking: stable event ID finds the same queue row. Crash after HTTP effect/before ACK: retry is deduplicated by Backend event ID. Failed/dead-letter commerce continues to block later same-session snapshots/finalize under the existing policy.

Use the offline copy migration only after stopping the gateway and completing or safely recovering any active session:

```bash
cd edge/pi_gateway
python3 scripts/merge_durable_store.py \
  --ledger /home/pi/data/edge_event_ledger.db \
  --queue /path/to/existing/pi_gateway_queue.db \
  --output /home/pi/data/pi_gateway_store.db
```

The output must be a new file. Queue IDs, retry states, ledger order, baseline/calibration, pending images, and receipts are preserved. Both source files remain unchanged for rollback. Use the output only when migration exits successfully and prints `Validated ...`; a failed migration may leave an incomplete destination for inspection. Never point a live gateway at a failed migration output. Change both path variables together. No automatic destructive merge is attempted.

## Backend schema and Flutter

Migration `20261006_0014` adds nullable globally unique `device_events.event_id` and nonnegative integer `session_carts.cart_version`. Existing product IDs are backfilled; duplicate/invalid historical IDs abort **before schema changes** and require explicit review. Existing cart projections start at version 1; new carts begin at 0 and increment on the first mutation. From `backend/`, run the normal `alembic upgrade head` with the intended database configured and backed up.

Events are reserved under the unique constraint before cart quantities are read or changed. Duplicate retries return the original ACK even with changed transport keys/correlation IDs. Reuse of an event ID for different commerce evidence conflicts; delivery timestamps are excluded from this semantic comparison. Each single interaction increments once; a multi-SKU bundle increments once when the complete bundle atomically applies. Duplicate events and matching fallback telemetry do not increment. Versioned REST/WS snapshots come from the persisted SessionCart.

Flutter uses `localCartVersion`; incoming versions must be strictly greater. Equal/older versions and legacy unversioned packets cannot replace a versioned local cart. Legacy timestamp protection remains for older servers. Every authenticated reconnect already receives the latest durable snapshot; a newer snapshot replaces the cart/version before later stale packets can roll it back. A same-version reconnect preserves the already-current projection.

## Environment

New option: `WEIGHT_ONSET_TIMEOUT_MS=10000`, required positive. The Pi example now uses the same store path for ledger and queue; existing `.env` files were not modified. `SHELF_1_CAMERA_FPS` and `SHELF_2_CAMERA_FPS` apply to CSI as well as USB. Keep production `VISION_BURST_FRAMES=1`, baseline/final frames 3, background sync enabled, preview disabled, and existing confidence thresholds. HTTP keep-alive expiry is 60 seconds with a bounded four-connection pool.

## Instrumentation and benchmark

Onset/settled, AI submitted/queue started/first frame/completed, fusion, ledger commit, outbox insertion, HTTP send, Backend receive/cart commit, WebSocket broadcast, and Flutter receive/apply are instrumented. Existing queue/capture/preprocess/inference durations remain. `GATEWAY_TIMING total_ms=... uart_read_ms=... uart_lines=...` is emitted every five seconds to quantify polling/SQLite/serial contention without logging every idle poll. Local stages record monotonic time; Unix time links processes. Flutter uses Stopwatches for parse/application durations. Backend and Flutter emit JSON `LATENCY_RECORD` entries; the AI worker emits `LATENCY_AI`, with stage logs supplying correlation before commerce IDs exist.

```bash
python3 scripts/cart_latency_report.py pi.log backend.log flutter.log
python3 scripts/cart_latency_report.py pi.log backend.log flutter.log --json
```

The report pairs Backend hop timings within the terminal cart-producing request while physical fusion-to-send starts at the first bundle child. The report produces count/p50/p95/max for all ten requested stage pairs, plus onset-to-Flutter, capture wait, and preprocessing. It counts bundle children once per physical onset, skips duplicate ACK traces, prefers the AI trace actually accepted by fusion, and excludes negative clock-skew durations. Missing stages show `n/a`; local monotonic stages take precedence over wall time. Keep runs from one Pi boot separate. Cross-process intervals require synchronized clocks; logs alone do not remove offset/skew.

A reproducible **host synthetic-camera microbenchmark**, not a Pi or commerce benchmark:

```bash
.venv313/bin/python scripts/benchmark_capture_wait.py --samples 30 \
  --fps 10,15,30 --output docs/benchmarks/20261006-host-capture-wait.json
```

It alternates old/new frame-selection behavior with a 110 ms simulated AI-queue delay, using the production capture/scheduler code and a persistent synthetic model. Measured capture wait in milliseconds:

| FPS | Count per mode | Before p50 | Before p95 | Before max | After p50 | After p95 | After max |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 30 | 84.829 | 89.787 | 93.678 | 0.016 | 0.034 | 0.043 |
| 15 | 30 | 55.248 | 59.114 | 60.437 | 0.024 | 0.044 | 0.049 |
| 30 | 30 | 30.299 | 35.942 | 37.060 | 0.017 | 0.042 | 0.103 |

Raw results: [20261006-host-capture-wait.json](benchmarks/20261006-host-capture-wait.json). These measurements isolate an already-available fresh frame. They do not establish Pi FPS preference, CPU contention, `.eim` runtime, network tails, or pickup-to-Flutter improvement. No real before/after onset→WebSocket or onset→Flutter p50/p95 is available from this host.

## Raspberry Pi runs

After Backend migration and, where needed, offline local-store migration:

```bash
cd /home/pi/Backend
AI_PREVIEW_ENABLED=false \
SHELF_1_CAMERA_FPS=15 SHELF_2_CAMERA_FPS=15 \
./scripts/run_pi_gateway.sh 2>&1 | tee /home/pi/data/pi-15fps.log
```

Repeat at 10 and 30 FPS with the same catalog, calibration, confidence, lighting, model, and scenario. Collect at least 30 pickups/returns per configuration, then simultaneous-shelf runs. Capture Backend and Flutter console logs as well. Compare p50/p95, unresolved/retry rate, capture FPS accepted by the driver, and CPU/throttling. Never select a faster configuration by discarding failures. Preview remains off; compare a separate preview-on run only to quantify its contention. `pidstat -t -p <gateway-pid> 1` (if available) and `vcgencmd get_throttled` help attribute camera, model, UART, SQLite, HTTP, and loop contention on Pi. The host benchmark cannot resolve those hardware questions.

Expected log shape:

```text
WEIGHT_ONSET onset=onset-... shelf=shelf_1 direction=PICKUP delta_g=-190.00
LATENCY_STAGE onset=onset-... stage=weight_onset at_ms=... monotonic_ms=...
LATENCY_STAGE onset=onset-... stage=ai_job_submitted at_ms=... monotonic_ms=...
INFERENCE_TIMING shelf=shelf_1 purpose=interaction capture_wait_ms=... preprocess_ms=... inference_ms=... total_ms=... frames=1 queue_wait_ms=... requested_frames=1 onset=onset-...
LATENCY_STAGE onset=onset-... event=weight-... stage=weight_settled at_ms=... monotonic_ms=...
FUSION status=CONFIRMED ...
LATENCY_STAGE onset=onset-... event=<commerce-id> stage=ledger_committed at_ms=... monotonic_ms=...
LATENCY_STAGE onset=onset-... event=<commerce-id> stage=http_send_started at_ms=... monotonic_ms=... priority=P0 attempt=1
LATENCY_RECORD {"event_id":"<commerce-id>","onset_id":"onset-...","cart_version":1,...}
WS_CART_APPLIED session=... quantity=1 updated_at=...
WS_CART_IGNORED reason=stale_version current=2 incoming=1
```

## Files and verification

Pi implementation: `models.py`, `weight_event_detector.py`, `shelf_vision.py`, `inference_scheduler.py`, `sensor_fusion.py`, `final_reconciliation.py`, `session_controller.py`, `edge_event_processor.py`, `event_ledger.py`, `durable_queue.py`, `backend_client.py`, `esp32_bridge.py`, `camera_pipeline.py`, `config.py`, `app.py`, `.env.example`, and `scripts/merge_durable_store.py` under `edge/pi_gateway/`. Existing `backend_event_sync.py` and `temp_cart.py` are reused.

Backend: `models/device_event.py`, `models/session_cart.py`, `schemas/device_event.py`, `schemas/temp_cart_telemetry.py`, `services/device_event_service.py`, `services/session_cart_service.py`, `services/session_cart_realtime.py`, `api/v1/endpoints/device_events.py`, and `api/v1/endpoints/device_telemetry.py` under `backend/app/`, plus migration `20261006_0014_onset_cart_version.py`.

Flutter: `live_temp_cart_model.dart`, `session_cart_realtime_service.dart`, `session_provider.dart`, plus `mobile/test/cart_version_test.dart`.

New Python tests: `test_weight_onset.py`, `test_transactional_outbox.py`, `test_cart_latency_report.py`, `test_uart_latency.py`, `backend/tests/test_cart_versions.py`, and `test_latency_schema_migration.py`. Existing camera/realtime/live-shopping/recovery fixtures were updated to represent truly fresh captures and to distinguish delivery metadata from immutable fusion evidence. Existing tests retain single/two-shelf, bundle pickup/return, wrong-shelf returns, calibration, ambiguity, low confidence, stale evidence, final reconciliation, retry, and restart coverage.

Python baseline: 635 passed. Expanded full suite: 681 passed in 25.53 seconds. Flutter: 32 passed, including stale/equal version and real-socket reconnect tests. Migration upgrade/downgrade and duplicate-history refusal were tested on isolated temporary SQLite databases. The offline store migration was tested with source-byte preservation and projection/pending-state recovery. `git diff --check` passed.

Final Python run isolates app-startup storage:

```bash
DATABASE_URL=sqlite:////private/tmp/latency-test-runtime.db .venv313/bin/python -m pytest -q
cd mobile && flutter test
```

The pre-task tracked worktree, including its already-modified demo database, was saved as `/private/tmp/backend-latency-preexisting.patch`. The current demo database's Git blob hash matches the pre-task snapshot (`bc5a92aae17530b39f2f55c0d8aeca734d5e9752`); this task did not change it. Existing work was not reverted or replaced. Future suite runs should use a scratch startup database as above.

## Remaining limits and next optimization

Actual Raspberry Pi/phone measurements, 10/15/30 FPS hardware comparisons, model hangs, preview contention, UART sample cadence, power-cut validation, and LAN tail latency remain unmeasured. A pre-settled raw-only onset is ephemeral across restart, as the prior speculative path was; durable settled evidence, confirmed events, pending images, outbox retry, baseline/calibration, projection replay, and final reconciliation survive restart. Rapid successive same-shelf transitions may require fresh inference when the confirmed inventory reference changes. No extra model instance was added.

The current Backend WebSocket registry is still process-local; use the existing single-worker deployment. Reconnect snapshots recover missed delivery, but realtime across multiple Backend workers requires separate shared pub/sub work. Backend→Pi unlock polling was left outside this task.

Next: perform matched Raspberry Pi 4 runs and select camera FPS from inference/capture/CPU and p95 commerce data, while holding unresolved rate and safety thresholds constant. Only after those measurements should additional capture/model changes be considered. Backend→Pi unlock push remains a separate optional change.
