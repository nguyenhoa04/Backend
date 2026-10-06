# Automatic weight readiness after static QR authorization

Repository branch: `refactor/restructure-monorepo-v2`. Firmware is the `nguyenhoa04/smart-vending` submodule. This change concerns pre-unlock weight readiness only. No database migration, Backend API change, Flutter change, or hardware flash was performed.

## Audit and exact root cause

`_start_session_from_pending()` starts the authorized session, restores its ledger projection, resets weight state, and calls `_prepare_unlock()`. An absent vision baseline makes unlock pending. `_advance_vision_workflow()` starts baseline inference only after `_all_shelves_stable()` reports every configured active shelf stable.

Firmware `sensor_task()` reads both independent HX711 converters continuously, but publishes a `SHELF_n: TOTAL=...` line only when its rounded filtered weight differs from `last_printed[n]` by more than 0.1 g. An idle shelf can remain silent. `STATUS` uses `shelf_service_get_primary_total()` and exposes only shelf 1. It cannot supply independent shelf 2 evidence.

The previous Pi quiet-weight resampler repeated locally cached values, including a primary value seeded by `STATUS`. This did not request current measurements from the silent second shelf and did not prove fresh readings after the new authorization. Previously proven plateaus could also survive `_reset_weight_state()`.

The fix reuses the existing shelf UART format, detector stability checks, polling thread, baseline coordinator, Backend inventory validation, and persistent inference worker.

## UART and firmware behavior

New command, terminated by a newline:

```text
WEIGHT_SNAPSHOT
```

`shelf_service_send_all_snapshots()` takes the existing shelf mutex for at most 50 ms, copies valid measurements for every configured physical shelf, releases the mutex, and publishes the existing format:

```text
SHELF_1: TOTAL=1050.0
SHELF_2: TOTAL=239.0
```

It does not read/tare/calibrate/reset the HX711, reset filters, update weight, or update change-publication state. Existing sensor sampling records the last successful conversion tick. Missing samples, nonfinite weights, and measurements older than 1,000 ms are skipped rather than repeatedly publishing a disconnected sensor's cached value. Busy/unavailable sensor state is retried by the Pi. Unsigned tick differences handle tick rollover.

UART command framing now retains split lines, dispatches coalesced newline/CRLF commands in order, and discards oversized lines through their terminator. This prevents a snapshot fragmented across driver reads, or combined with `PING`, from being silently lost. `STATUS` retains its primary-shelf semantics. The Pi parser is unchanged.

## Pi prime state machine

```text
AUTHORIZED + baseline required
  -> clear pre-session detector samples/proof
  -> PRIME: WEIGHT_SNAPSHOT immediately
  -> receive independent fresh SHELF_n samples
  -> repeat at configured interval while any active shelf is not ready
  -> all active shelves meet fresh sample count + detector window/spread
  -> READY: stop snapshot requests
  -> baseline inference for all active shelves
  -> unchanged Backend inventory validation
  -> valid baseline and ready weights -> UNLOCK

PRIME deadline with missing/unstable shelves
  -> BLOCKED: no further snapshot requests; no unlock; no commerce event
```

`_BaselineWeightPrime` stores the monotonic start/deadline scheduling data, attempt count, per-shelf fresh-sample counts, readiness logs, and terminal timeout. Snapshot requests are scheduled before the UART write, so failures do not flood commands. The snapshot send path does not sleep on write failure. UART ownership remains with the gateway polling architecture; no new background reader or worker is introduced.

Before baseline inference, every active shelf must have at least the unchanged detector window size of UART samples received strictly after prime start, and `WeightEventDetector.is_stable(shelf)` must be true. `_start_baseline_weight_prime()` resets the detector without supplying cached weights. Quiet local resampling is disabled while baseline unlock is pending. `STATUS` can seed primary telemetry, but cannot count toward readiness. Configuration supports shelf 1, shelf 2, or both independently; one of two ready shelves cannot start inference.

`WeightEventDetector.process(..., baseline_only=True)` uses the existing full sample window, median, and spread checks to establish a load-cell reference. It never creates an onset, weight event, pickup/return, fusion result, or cart mutation. This also applies while baseline inventory is invalid and being retried. Baseline inference is triggered, not camera initialization; capture loops remain independent.

After valid baseline and unlock, the same detector returns to normal onset/settled processing. Parallel speculative AI, `onset_id`, one-frame interaction inference, fusion validation, transactional outbox, reconciliation, Backend `cart_version`, and Flutter stale-version protection are unchanged.

Readiness timeout sets `hardware.sync_state=baseline_weight_blocked`, identifies missing/unstable shelves, and leaves the authorized session locked. Manual unlock cannot bypass pending readiness, including a baseline job that completes after weight timeout. A successful weight prime does not time out merely because baseline inference/inventory validation takes longer than three seconds. If weight stability is lost while baseline is pending after the original deadline, unlock remains blocked.

An authorized restart without a valid persisted baseline starts a new prime and requires a full fresh sample window. Existing shopping/unlocked/pending-checkout recovery retains its durable vision baseline, ledger, and final-reconciliation behavior; it does not recapture a new shopping baseline. Existing invalid-inventory baseline retry remains in place once weights are ready.

## Settings

Add to the Pi `.env` if defaults need overriding; `.env.example` documents them:

```dotenv
ACTIVE_SHELVES=shelf_1,shelf_2
BASELINE_WEIGHT_SNAPSHOT_INTERVAL_MS=150
BASELINE_WEIGHT_PRIME_TIMEOUT_MS=3000
```

Both new integer settings must be positive. No stability window/spread, AI confidence, or inventory-matching threshold was reduced. Existing `.env` files were not changed.

## Files changed

Backend/Pi repository:

- `edge/pi_gateway/session_controller.py`: prime scheduling/freshness gate, baseline-only sampling, timeout and manual-unlock guard.
- `edge/pi_gateway/weight_event_detector.py`: baseline-only sampling using the existing stability rules.
- `edge/pi_gateway/esp32_bridge.py`: optional non-sleeping command failure path used by snapshots.
- `edge/pi_gateway/config.py`, `edge/pi_gateway/.env.example`: two validated settings.
- `edge/pi_gateway/tests/test_baseline_weight_prime.py`: new readiness, timeout, noise, configuration, onset-resumption, and recovery tests.
- Existing tests adapted from STATUS/cache readiness to fresh snapshot readiness: `test_demo_baseline_startup.py`, `test_live_shopping_path.py`, `test_pi_camera_setup.py`, `test_shelf_two_pickup_recovery.py`, `test_two_shelf_vision.py`, `test_uart_latency.py`.
- This report. No Backend service/schema or Flutter code changes.

Firmware submodule:

- `esp32_node_1/components/command_service/command_service.c`: command dispatch and bounded UART line framing.
- `esp32_node_1/components/shelf_service/shelf_service.c`: mutex-safe read-only all-shelf publication and conversion freshness.
- `esp32_node_1/components/shelf_service/include/shelf_service.h`: snapshot API declaration.
- `esp32_node_1/tests/weight_snapshot_test.c`, `tests/run_weight_snapshot_tests.py`, and six small `tests/host_stubs/` headers: executable host tests against production C code.

Unrelated preexisting databases, macOS metadata, and firmware `build_macos` changes are not part of this change. Build validation used a new temporary directory and a copied temporary sdkconfig.

## Verification

Full Python suite (including the complete Pi suite): **700 passed in 24.23 seconds**. Tests cover automatic QR/pending dispatch, idle shelves, one sample insufficient, repeated snapshots for both shelves, missing second shelf, stale/STATUS rejection, full fresh window, spread/noise rejection, bounded attempts, timeout without unlock/uncertainty, no pre-baseline onset/event, normal post-baseline speculative AI, single/two-shelf modes, restart, late baseline/manual-unlock safety, calibrated commerce, recovery, final reconciliation, idempotency, and cart versions. `git diff --check` passed for both repositories' scoped changes.

Firmware host tests: **7 groups passed**, compiling the actual command/shelf service with `-Wall -Wextra -Werror`. They verify command recognition, both shelves, byte-for-byte state preservation/no HX711 calls, unavailable/stale/nonfinite measurements, mutex failure, fragmented/coalesced/oversized UART input, tick rollover, and unchanged STATUS behavior.

ESP32 build: **passed**, ESP-IDF `v6.1-dev-6126-ge9da155a726`, existing Python 3.13 IDF environment. Image `/private/tmp/baseline-prime-esp32-build/esp32_node.bin`, size **185,312 bytes** (`0x2d3e0`), app partition 82% free. The default Python 3.14 IDF environment had missing dependency versions; the already-installed 3.13 environment worked. Build required execution outside the sandbox because ESP-IDF's component manager checks process state. No firmware was flashed.

Commands used:

```bash
DATABASE_URL=sqlite:////private/tmp/baseline-prime-tests.db .venv313/bin/python -m pytest -q
.venv313/bin/python firmware/esp32_node_1/tests/run_weight_snapshot_tests.py
```

Flutter code is unchanged; no new Flutter test run was necessary for this task.

## Update, flash, and run

Deploy the firmware snapshot command and Pi readiness flow together. The Backend firmware gitlink must point to the revision containing `WEIGHT_SNAPSHOT`; the old revision does not understand the command. Publish the scoped firmware sources/tests first, then the Backend commit referencing that revision. Existing `build_macos` artifacts and other unrelated dirty files are excluded from these commits.

Update the Pi checkout and its pinned firmware revision:

```bash
cd /home/pi/Backend
git pull --ff-only origin refactor/restructure-monorepo-v2
git submodule update --init --recursive
```

On a machine with ESP-IDF installed and the updated submodule checked out:

```bash
source /path/to/esp-idf/export.sh
cd Backend/firmware/esp32_node_1
idf.py -B /tmp/esp32-weight-snapshot-build build
idf.py -B /tmp/esp32-weight-snapshot-build -p /dev/ttyUSB0 flash monitor
```

Choose the actual USB port (`/dev/cu.usbserial-...` on macOS or `COM5` on Windows). Flash the ESP32 before running the updated Pi readiness flow. Monitor over USB; the Pi remains the owner of its own UART connection.

On this macOS host, the already-validated Python environment and completed image can be used directly (replace the USB port):

```bash
source /Users/thanhhoa/.espressif/python_env/idf6.2_py3.13_env/bin/activate
source /Users/thanhhoa/esp/esp-idf/export.sh
cd /Users/thanhhoa/Documents/Backend/firmware/esp32_node_1
idf.py -B /private/tmp/baseline-prime-esp32-build \
  -D SDKCONFIG=/private/tmp/baseline-prime-esp32-sdkconfig \
  -p /dev/cu.usbserial-REPLACE_ME flash monitor
```

Then run the gateway with the existing configured environment/model/cameras:

```bash
cd /home/pi/Backend
ACTIVE_SHELVES=shelf_1,shelf_2 AI_PREVIEW_ENABLED=false ./scripts/run_pi_gateway.sh
```

No database or NVS migration is required for this change. Firmware freshness timestamps are RAM-only and rebuild through normal sensor sampling.

Expected Pi logs after QR authorization:

```text
Pending unlock detected | session=...
BASELINE_WEIGHT_PRIME_STARTED session=... shelves=['shelf_1', 'shelf_2'] timeout_ms=3000
WEIGHT_SNAPSHOT_REQUESTED attempt=1 sent=True
BASELINE_WEIGHT_SAMPLE shelf=shelf_1 weight_g=1050.00 samples=1 stable=False
BASELINE_WEIGHT_SAMPLE shelf=shelf_2 weight_g=239.00 samples=1 stable=False
... requests/samples at bounded intervals ...
BASELINE_WEIGHT_READY shelf=shelf_1 samples=5
BASELINE_WEIGHT_READY shelf=shelf_2 samples=5
BASELINE_AUTO_TRIGGERED session=... shelf=shelf_1
BASELINE_AUTO_TRIGGERED session=... shelf=shelf_2
BASELINE_INVENTORY_MATCH session=... shelf=shelf_1 ...
BASELINE_INVENTORY_MATCH session=... shelf=shelf_2 ...
UART -> ESP32 | UNLOCK
```

Failure example:

```text
BASELINE_WEIGHT_PRIME_TIMEOUT session=... missing_or_unstable=['shelf_2'] attempts=...
```

## Known limitations

The ESP32 must be updated; older firmware safely times out while remaining locked. Snapshot read/write and command framing were compiled and unit tested, but real QR scans, load-cell timing, USB/UART faults, and unlock hardware were not exercised on this host. A three-second prime may require configuration tuning for unusually slow/noisy sensors; thresholds remain unchanged. UART lines retain the existing format without source timestamps/request IDs, so Pi freshness means arrival after prime start, supplemented by the firmware conversion-age guard.

A timed-out prime is terminal for that local authorized attempt and does not retry forever. Repair the missing/unstable hardware and restart the gateway while the session is still authorized to start a new bounded prime; otherwise follow the existing session-reset/review process. A persisted shopping baseline is retained during recovery rather than being replaced by startup inference. The previously optimized commerce pipeline is outside this change.
