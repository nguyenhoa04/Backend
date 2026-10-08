# Door-close checkout — 2026-10-08

Repository branch: `refactor/restructure-monorepo-v2`. Firmware uses the existing `firmware` submodule. No production database migration, hardware flash or deployment was performed. Existing calibration work and unrelated database/build files were preserved.

Follow-up physical door/lock lifecycle fix: see [physical-door-lock-lifecycle.md](physical-door-lock-lifecycle.md). The five-second timer now applies only while waiting for a physical open; ACTIVE keeps the relay unlocked until a real debounced close.

Follow-up hardware checkout version fix: see [cart-version-semantics.md](cart-version-semantics.md). SESSION_FINAL now compares authoritative CONFIRMED-group counts separately from the monotonic UI cart projection revision.

## 1. Audit: previous critical path

Previously, a physical MC-38 close marked vision `door_closed`. Pi waited for pending interactions and stable shelves, requested FINAL inventory for **every active shelf** using the persistent inference worker, and passed that evidence through FinalInventoryReconciler. Only then did it send `door_closed`, `cart_ready`, and call legacy `finalize-cart`. The configured two-second finalization grace also gated that request; it was not a measured hardware latency. Backend committed the order/inventory separately from wallet/payment completion. There was no declared contiguous interaction-sequence barrier.

Already present and reused: debounced MC-38 (three samples, 20 ms polling), five-second relay re-lock independent of the sensor, onset/speculative AI, one persistent `.eim` worker, bounded AI retries, calibrated fusion and bundle reconciliation, Ledger/Outbox shared-file transaction support, restart replay, HTTP wake with persistent pooled httpx client, authoritative versioned SessionCart, and authenticated lifecycle/cart WebSocket snapshots. No real wallet hold/reservation exists; unlock balance validation is not a hold. No pseudo-hold was added.

## 2. New architecture and states

```text
ACTIVE: CONFIRMED -> atomic interaction ledger/outbox -> TempCart projection

real debounced DOOR CLOSED -> freeze onset admission
  ├─ LOCK: confirm known relay/lock state -> checkout_started -> Flutter processing
  ├─ DRAIN: finish pre-close onsets, jobs/retries, fusion evidence (bounded)
  └─ FINAL WEIGHT: fresh distinct post-close ADC samples -> spread/slope/window
              ↓ join
    consistent -> FAST_FINAL (no final inference)
    affected shelves -> targeted final AI -> existing FinalInventoryReconciler
        unique independent evidence -> RECOVERED_FINAL
        ambiguous/invalid/timeout -> REVIEW_REQUIRED (no automatic charge)
              ↓ atomic SESSION_FINAL + HTTP outbox
        PHYSICAL_READY; unlock/session gate remains closed
              ↓ immediate worker wake; earlier products ACK first
        Backend sequence/cart assertion barrier
              ↓ one transaction: order/inventory/wallet/purchase/payment/session
        COMPLETED + receipt/balance -> versioned WebSocket -> Flutter
              ↓ Backend COMPLETED ACK
        SESSION_READY
```

`PHYSICAL_READY` describes a persisted final with known closed/locked cabinet, not permission to admit another customer. REVIEW_REQUIRED, AWAITING_EVENTS and payment failures keep the session gate closed. Empty carts also require the final protocol and Backend ACK; they create no order/debit. Raw RELAY OFF, firmware `SESSION: ended`, force-finalize without physical close, or a STATUS cache cannot substitute for the boundary.

Local happy-path work approximates `max(lock, drain, final-weight settle) + decision + commit`. No fixed finalization sleep or full-shelf final AI is required on FAST_FINAL.

## 3. Files changed

Pi:

- `edge/pi_gateway/checkout.py` (new coordinator/window/invariant/recovery join).
- `session_controller.py`, `weight_event_detector.py`, `shelf_vision.py`, `sensor_fusion.py`, `edge_event_processor.py` (boundary, draining, targeted final jobs, durable open-duration recovery).
- `event_ledger.py`, `durable_queue.py`, `backend_client.py` (final transaction, ordering, retryable ACK, send traces).
- `uart_parser.py`, `config.py`, `.env.example` (ADC freshness proof and configurable safety windows).
- New checkout/latency report tests; physical-close contract updates in existing controller tests.

Backend:

- `app/models/session_finalization.py`, `app/schemas/session_finalization.py`, `app/services/session_finalization_service.py` (new immutable final protocol).
- `device_event.py`, `shopping_session.py`, `db/base.py`, migration `20261008_0015_session_finalization.py`.
- `api/v1/endpoints/sessions.py`, `device_events.py`, `services/device_event_service.py`.
- `order_service.py`, `payment_service.py`, `shopping_session_service.py` (transaction ownership and legacy bypass guard).
- `session_lifecycle.py`, `session_lifecycle_service.py`, `session_cart_realtime.py` (versioned processing/review/receipt, wallet balance, traces).
- New finalization, migration, concurrent retry and opt-in host benchmark tests.

Flutter:

- Lifecycle model, SessionCartRealtimeService, SessionProvider, SessionActiveScreen, and `test/session_lifecycle_test.dart`.

Firmware additions for this task:

- `door_session_service` implementation/header: immutable MCU tick boundary on real debounced active-session close.
- `shelf_service` implementation/header/CMake: ADC sequence and read-only FINAL_WEIGHT_SNAPSHOT.
- `command_service` dispatch; snapshot/calibration host test stubs; new real-debouncer host test/runner and GPIO stub.
- Prior uncommitted calibration/NVS restoration work remains in the same firmware checkout. This report does not attribute that earlier work to checkout optimization.

Tools/report: `scripts/checkout_latency_report.py`, `docs/benchmarks/20261008-host-checkout.json`, this report.

## 4. Signed physical invariant and FAST_FINAL

For each active shelf:

`expected = measured baseline + sum(CONFIRMED signed physical delta)`.

PICKUP deltas are negative and RETURN deltas positive. Bundle children carry the same full physical measurement; it is counted **once** by weight-event/onset/group identity. Conflicting duplicate physical measurements invalidate the fast path. Drift marks suspicious metadata; it never selects a SKU or changes cart. Matching stable observations can clear ordinary drift flags. After a pre-close job finishes draining, its CONFIRMED signed delta may also explain and clear a transient movement flag against the fresh final weight. Restart-required suspicion remains sticky until recovery vision, even when weight matches.

FAST_FINAL requires all active shelves fresh and stable, expected/actual within the existing calibrated fusion tolerance capped by the existing stable sensor spread, no remaining suspicious flags/unresolved physical events, no abnormal hardware/security event, known lock state and successful drain. Confidence thresholds were not lowered. STUCK_OPEN persists a warning/safety state and never fabricates close or charge.

## 5. Fresh final weight and bounded branches

A collector uses a five-sample bounded window, minimum time span, spread and least-squares absolute slope. Every production final sample must be a tagged firmware line:

```text
SHELF_1: TOTAL=570.0; FINAL=1; SAMPLE_SEQ=42; AFTER_CLOSE=1
```

The MCU checks the successful calibrated ADC acquisition timestamp against its actual debounced physical-close tick and the existing one-second freshness bound. Repeated snapshots preserve `SAMPLE_SEQ`; Pi rejects duplicate/out-of-order identities, including correct uint32 rollover handling. Cached quiet resampling, normal untagged UART weights and STATUS weight do not count. FINAL_WEIGHT_SNAPSHOT never reads/tare/calibrates HX711 synchronously, writes NVS, or modifies filters. Existing WEIGHT_SNAPSHOT output remains compatible.

Pre-close onsets may settle after the boundary and reuse their compatible AI. New normal onsets cannot begin after it. A stable post-close excursion away from the detector reference is abnormal evidence. Drain, lock and weight deadlines produce explicit nonpayable reasons; deadline expiry is not success.

## 6. Targeted recovery

Affected shelves are the union of mismatch, suspicious metadata and shelves implicated by unresolved evidence. Only these receive FINAL jobs; the persistent worker remains serialized. Frames must be valid and captured after close. The unchanged FinalInventoryReconciler uses vision count differences, immutable ledger and independent weight to prune bounded SKU/quantity solutions. Ambiguity cannot be resolved by nearest weight.

A unique correction still enters through CONFIRMED fusion results and the ordinary durable interaction transaction. No-net reconciliation remains supported. After correction, unresolved count and physical weight invariants are checked again. AI deadline, stale/invalid image, unavailable reconciler, drain timeout or remaining conflict produces REVIEW_REQUIRED. A running native `.eim` call cannot be forcibly killed by cancelling its future; its result cannot override the durable timeout decision.

## 7. SQLite transaction/recovery

The shared edge SQLite file adds:

- `edge_checkout_state`: baseline weight, open/close Unix timestamps, suspicion, abnormal state and trace.
- `edge_session_final`: one immutable `<session_id>:final` payload per session.

```text
BEGIN IMMEDIATE
  INSERT immutable edge_session_final
  INSERT durable HTTP outbox row (same connection/file)
COMMIT
wake sender
```

Interaction ledger/outbox transactions and projection replay remain intact. A payable final seals its commerce stream. A failure before COMMIT leaves neither final nor outbox. A crash after COMMIT reuses the same final and retry identity. Delivery post-commit receipts are diagnostic metadata written separately; losing one can omit a timing stamp, not lose commerce evidence.

A recovered closed session rechecks branches with new samples and conservatively requires recovery. Saved monotonic readings are discarded across process restart; original Unix close identity remains. A final already delivered but missing local ACK restores the admission gate. Even a COMPLETED ACK cannot release admission until current closed/locked hardware is known; a reopen after final commit keeps admission blocked. Persisted door-open age prevents a Pi restart from restarting the open-door allowance; unknown recovered age blocks the fast path.

Separate Ledger/Outbox files are **not atomic**. Production checkout blocks automatic finalization in that configuration. Stop the gateway and use the existing offline `scripts/merge_durable_store.py`, validate output, preserve originals, and set both paths to the same new file. Do not switch databases during shopping.

## 8. Backend transaction and ordering

Each confirmed product child carries a dense positive `interaction_sequence`; bundles still increment SessionCart version once. DB uniqueness enforces `(session_id, interaction_sequence)` alongside immutable unique event ID.

The Pi final contains ordered included IDs, last sequence/ID, projected items/version, expected/actual weights, lock/close proof and reasons. Final delivery waits for preceding product messages and checkout_started ACK. Checkout presentation may precede product retry completion but cannot overtake prior unlock/open events.

Backend reserves/locks session and unique final record. Missing `1..N` returns durable HTTP 202 AWAITING_EVENTS, with no order/debit. The sender retries the same immutable body; 202 is not a successful terminal queue ACK. Extra/unsequenced/conflicting events, mismatched cart version or SKU quantities produce REVIEW_REQUIRED. Backend bills its own CONFIRMED-event SessionCart and captured unit prices, not Pi prices.

One outer DB transaction owns order/inventory, wallet row lock, unique PURCHASE, PaymentAttempt, paid order and completed session, final ACK and lifecycle version. Financial work uses a savepoint; a business failure rolls it back while retaining the outer session/final reservation until a nonpayable failure is durable. This prevents a concurrent retry from paying between rollback and failure persistence. Generic exceptions roll back the entire transaction.

Existing unique `orders.session_id` plus unique `wallet_transactions(order_id, transaction_type)` provide one PURCHASE per session through its unique order. The final table's session PK and unique final ID are additional durable guards. Duplicate finals return the cached receipt. Product and final writers share PostgreSQL session-lock order; SQLite obtains the writer reservation and refreshes session state before mutation. New post-completion product events are rejected, while duplicate immutable events still ACK.

## 9. Flutter lifecycle

Backend checkout_started publishes `processing` without debit. A successful payment COMMIT publishes completed session, order lines/amount/payment status, cart version and wallet balance. REVIEW_REQUIRED explicitly says no payment. Completion/navigation requires authoritative completed session plus paid order (or valid zero-cost empty completion).

Provider only accepts higher lifecycle versions once versioned state is known; equal/older/unversioned packets cannot roll it back. Version ordering takes precedence over timestamps. Legacy timestamp and terminal guards remain for old servers. Authenticated reconnect already supplies authoritative cart/lifecycle snapshots; REST remains a recovery path. The existing wallet provider is refreshed on paid completion.

## 10. Configuration and migration

New Pi settings (example defaults):

```dotenv
DOOR_OPEN_WARNING_MS=60000
DOOR_STUCK_OPEN_MS=180000
FINAL_DRAIN_TIMEOUT_MS=10000
FINAL_LOCK_TIMEOUT_MS=3000
FINAL_WEIGHT_WINDOW_SIZE=5
FINAL_WEIGHT_MAX_SPREAD_G=6.0
FINAL_WEIGHT_MAX_SLOPE_G_PER_SEC=3.0
FINAL_WEIGHT_MIN_WINDOW_MS=400
FINAL_WEIGHT_TIMEOUT_MS=10000
FINAL_AI_DEADLINE_MS=10000
```

Retain `BASELINE_WEIGHT_SNAPSHOT_INTERVAL_MS=150`, shared Ledger/Queue paths, `BACKGROUND_SYNC_ENABLED=true`, `SENSOR_FUSION_ENABLED=true`, preview off, existing calibrated confidence/tolerances and one-frame normal interaction path. The old `SESSION_FINALIZE_DELAY_SECONDS` only affects legacy/test adapters. `LOCK_CLOSE_IS_DOOR_CLOSE` no longer manufactures physical commerce close.

Backend migration 0015 adds nullable sequence/uniqueness, checkout_state/checkout_version and session_finalizations. PostgreSQL enum labels are added through an autocommit block; downgrade retains historical labels. Existing SessionCart cart_version from 0014 is reused. No production database was upgraded in this task.

Back up the intended database, stop admission/finish existing sessions, configure DATABASE_URL, then:

```bash
cd backend
../.venv/bin/alembic upgrade head
```

Use `AUTO_PAY_ON_FINALIZE=true` for automatic atomic wallet checkout. Updated firmware is required before enabling the new Pi final path; old firmware safely reaches WEIGHT_TIMEOUT/REVIEW_REQUIRED. Historical in-flight events without sequences are not fabricated/backfilled as a contiguous commerce stream; recover/review them before rollout.

## 11. Tests and measured benchmark

Commands:

```bash
python -m pytest -q
cd mobile
flutter test
flutter analyze lib/features/sessions/data/models/session_lifecycle_model.dart \
  lib/features/sessions/data/services/session_cart_realtime_service.dart \
  lib/features/sessions/presentation/providers/session_provider.dart \
  lib/features/sessions/presentation/screens/session_active_screen.dart \
  test/session_lifecycle_test.dart
cd ..
python3 firmware/esp32_node_1/tests/run_weight_snapshot_tests.py
python3 firmware/esp32_node_1/tests/run_calibration_runtime_tests.py
python3 firmware/esp32_node_1/tests/run_door_close_tests.py
```

Final combined Python suite: **765 passed, 1 skipped** (the opt-in timed benchmark), one existing passlib/crypt deprecation warning. This covers **496 Pi tests** and **269 Backend tests**; the separate timed benchmark passed all **20** runs. Flutter: **34 passed**; analyzer on the five touched model/service/provider/screen/test files reported **no issues**. `git diff --check` passed in the main repository and scoped firmware sources/tests. Firmware additionally completed a full ESP-IDF build in `/private/tmp/checkout-final-esp32-build`; no flash. Host groups: 8 snapshot, 14 calibration, 3 real door/debounce assertions, all pass. Migration upgrade/downgrade was tested against an isolated SQLite old schema. PostgreSQL locks/enum migration were inspected but no live PostgreSQL instance was available.

Opt-in measured host benchmark (new log filename per run to avoid mixing repeated runs):

```bash
CHECKOUT_BENCH_LOG=/tmp/checkout-host-20.log CHECKOUT_BENCH_RUNS=20 \
  python -m pytest backend/tests/test_checkout_host_benchmark.py -q
python3 scripts/checkout_latency_report.py /tmp/checkout-host-20.log
```

20 passes measured real shared edge SQLite, background sync, Backend order/payment transaction and authenticated WebSocket. ADC/cameras were simulated, at 110 ms between distinct samples. HTTP used in-process MockTransport; Backend DB was in-memory SQLite. This does not measure Pi CPU, `.eim`, real network, physical vibration/door lock, or Flutter rendering.

| Door close → stage | Count | p50 ms | p95 ms | max ms |
|---|---:|---:|---:|---:|
| Local final commit | 20 | 584.406 | 590.072 | 590.807 |
| Backend final receive | 20 | 605.773 | 615.161 | 616.306 |
| Payment commit | 20 | 627.412 | 637.587 | 639.422 |
| Receipt WebSocket broadcast | 20 | 630.864 | 640.451 | 644.181 |
| Flutter receipt | 0 | unavailable | unavailable | unavailable |

These timings include developer-host scheduling; the report retains all valid samples. Raw before-change hardware timings are unavailable. No numerical speedup or “instant payment” claim is made. Full metrics and environment are in `docs/benchmarks/20261008-host-checkout.json`.

## 12. Pi command and real hardware measurement

After applying migration/configuration and deploying the verified firmware through the existing hardware workflow:

```bash
cd /home/pi/Backend/edge/pi_gateway
python3 app.py 2>&1 | tee /home/pi/checkout-pi.log
```

Use the existing Pi runtime that provides Picamera2/Edge Impulse dependencies. Collect Backend server logs and `flutter logs` for the same sessions; synchronize Unix clocks. From the repo root:

```bash
python3 scripts/checkout_latency_report.py \
  /path/to/checkout-pi.log /path/to/backend.log /path/to/flutter.log
```

The dependency-free report calculates count/p50/p95/max for all four required close-to stages and additional processing/payment/WebSocket stages. Local pairs use monotonic clocks with process clock identity; cross-host pairs use Unix clocks. Missing stages remain count=0/null; skewed negative intervals are excluded. This tool cannot remove NTP offset or replace hardware measurement.

## 13. Expected logs

Pi (example stages, not a performance claim):

```text
CHECKOUT_STAGE session=<id> stage=door_closed_detected at_ms=... monotonic_ms=... edge_clock_id=...
CHECKOUT_STAGE session=<id> stage=lock_started ...
CHECKOUT_STAGE session=<id> stage=drain_started ...
CHECKOUT_STAGE session=<id> stage=final_weight_started ...
CHECKOUT_STAGE session=<id> stage=lock_confirmed ...
CHECKOUT_RECORD {"session_id":"<id>","checkout_started_sent_at_unix_ms":...}
CHECKOUT_STAGE session=<id> stage=drain_completed ...
CHECKOUT_STAGE session=<id> stage=final_weight_stable ...
CHECKOUT_STAGE session=<id> stage=fast_final_decided ...
CHECKOUT_STAGE session=<id> stage=final_outbox_queued ...
CHECKOUT_STAGE session=<id> stage=session_final_committed ...
CHECKOUT_DECISION session=<id> result=FAST_FINAL reasons=[] physical_ready=True session_ready=false
CHECKOUT_RECORD {"session_id":"<id>","final_http_send_started_at_unix_ms":...}
SESSION_READY session=<id> final_event=<id>:final
```

Exceptional path includes final_ai_started/final_ai_completed/reconciliation_completed, or explicit DRAIN_TIMEOUT/WEIGHT_TIMEOUT/AI_TIMEOUT/AMBIGUOUS_OR_WEIGHT_CONFLICT in the durable REVIEW_REQUIRED payload. Open-door safety logs `DOOR_SAFETY ... event=stuck_open` without close/payment.

Backend:

```text
SESSION_STATUS_BROADCAST session=<id> status=processing ... payment=None
SESSION_FINAL_ACK session=<id> final_event=<id>:final state=COMPLETED reason=None
CHECKOUT_RECORD {"session_id":"<id>","backend_final_received_at_unix_ms":...,"backend_payment_committed_at_unix_ms":...}
SESSION_STATUS_BROADCAST session=<id> status=completed ... payment=paid
CHECKOUT_RECORD {"session_id":"<id>","websocket_receipt_broadcast_at_unix_ms":...}
```

Flutter:

```text
CHECKOUT_RECORD {"session_id":"<id>","flutter_processing_received_at_unix_ms":...,"lifecycle_version":2}
CHECKOUT_RECORD {"session_id":"<id>","flutter_receipt_received_at_unix_ms":...,"lifecycle_version":3}
CHECKOUT_STALE_IGNORED session=<id> version=2
```

## 14. Known limitations and next optimization

- No hardware before/after numbers or end-to-end Flutter p50/p95 exist yet. Measure real cabinet vibration and final ADC window first; tune sampling/window with evidence, not confidence thresholds.
- Lock confirmation reflects the existing MCU relay/software state. There is no independent latch-position sensor; actual mechanical locking cannot be independently proved by this hardware.
- Native inference can hang the sole model thread; bounded coordinator timeout prevents payment but process recovery may still be needed.
- REVIEW_REQUIRED/payment failure remains durable and nonpayable. An operator resolution/retry workflow is a follow-up; this task does not invent an automatic unlock or charge policy. With automatic payment disabled, PAYMENT_REQUIRED also keeps the Pi admission gate closed pending an explicit supported ACK/recovery policy.
- Backend WebSocket registry is process-local, matching the current single-worker deployment. Multi-worker fanout requires a shared transport.
- There is no wallet hold. A real reservation/authorization lifecycle should be a separate, fully transactional feature if the business requires it.
- Production configuration must use the shared edge DB and updated tagged final-snapshot firmware; older/unsequenced active sessions require review during rollout.

Next: collect 20–50 real pickup/return/empty/bundle sessions on Pi, merge all three logs, and profile final ADC capture interval/vibration, SQLite commit and HTTP wake. Optimize the measured largest stage while preserving the same fusion, sequence and payment invariants. Backend→Pi push remains separate from this checkout work.
