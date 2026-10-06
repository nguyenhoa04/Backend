# Two-Shelf Vision Architecture

The Raspberry Pi gateway uses one camera and one load cell per shelf:

- `shelf_1`: Logitech C270 through OpenCV/V4L2 `/dev/video0`, 320x240@30;
- `shelf_2`: Raspberry Pi Camera v3 Wide (IMX708 Wide), Picamera2/CSI camera 0;
- both shelves: independent HX711 readings received from ESP32 over UART;
- one persistent Edge Impulse `ImageImpulseRunner` shared by both shelves.

## Runtime components

`Picamera2FrameSource` and `UsbCameraFrameSource` run independent background
capture threads. Each publishes into a single-slot `LatestFrameBuffer`, so slow
inference never creates a stale frame backlog. `ShelfCameraManager` selects the
buffer for a requested shelf.

Published NumPy frames are read-only and shared with inference without a full
frame copy. Capture producers must never reuse or mutate a published image;
consumers needing a writable frame request an explicit copy. Replacing the
buffer slot leaves images held by in-flight readers alive.

`InferenceWorker` owns the only loaded `.eim` runner. Baseline, interaction, and
final-inventory jobs from both shelves enter one FIFO queue. Each job requests
fresh frames captured after that job begins and performs majority voting over
per-frame product counts.

Set `VISION_BURST_FRAMES=1` for low-latency shopping: a single valid fresh frame
produces inventory evidence, but **only weight + vision confirmed by SensorFusion**
can mutate TempCart. The interaction default is 1. Keep `VISION_BASELINE_FRAMES=3` and
`VISION_FINAL_FRAMES=3` for robust baseline/final majority voting. No model
inference runs while idle or without a queued baseline, interaction, or final job.

Every job logs `INFERENCE_TIMING shelf=... purpose=... capture_wait_ms=...
preprocess_ms=... inference_ms=... total_ms=... frames=... queue_wait_ms=...
requested_frames=...`. Capture wait measures time waiting for fresh frames;
preprocessing includes letterboxing and SDK feature packing; inference measures
the runner's `classify()` call. Values are summed over the job's frames. Total
time runs from queue submission through inventory voting, including queue wait;
it excludes subsequent fusion and backend delivery. Failed/incomplete jobs also
log timings and the attempted inference frame count. These are host wall-clock
timings, not only the model's internal DSP/classifier timing.

Shopping supports atomic multi-item pickup/return bundles. A successful
one-frame inventory diff is checked against the summed calibrated weights and
tolerances, then emits one deterministic quantity-aware event per changed SKU.
Ambiguous or mismatching frames receive a bounded fresh-frame retry on the same
worker. An aggregate weight mismatch first uses CPU-only, stock/cart-
bounded quantity completion with mandatory visual identity and exactly one
compatible bundle; other failed retries and mixed directions remain unresolved.
See [Interaction bundles](interaction-bundles.md) for the algorithm, evidence,
delivery ordering, configuration, and recovery behavior.
Raw significant loadcell transitions may also queue one speculative fresh frame
on the same persistent worker. Only a stable independent WeightEvent can adopt
that result, and unchanged fusion checks must pass. Invalid/stale/incompatible
previews are discarded in favor of a normal fresh stable-frame job. No inference
is continuous, and raw-only previews are never cart or ledger interactions.
See [Realtime latency](realtime-cart-latency.md) for delivery lanes and tracing.

`ShelfVisionCoordinator` owns the active session's baseline, current observed
inventory, pending weight-triggered bursts, and final inventory. It persists
this state in the edge `EventLedger` SQLite database.

## Session sequence

1. The gateway receives an authorized session but does not unlock immediately.
2. Active shelf load cells must report stable readings.
3. Baseline jobs run for active cameras. Invalid, incomplete, unstable, or
   unexpectedly mapped inventory blocks unlock and is retried.
4. The gateway asynchronously reads current cabinet stock from the authenticated
   `GET /api/v1/device/inventory?sku=...` endpoint for active shelf SKUs. Only a
   matching camera/backend inventory is persisted as a valid session baseline,
   then `UNLOCK` is sent.
5. During shopping the cameras only capture their latest frames. A stable
   `WeightEvent` selects its own shelf camera and queues a short inference
   burst. Negative deltas become pickup candidates; positive deltas become
   return candidates.
6. `SensorFusionEngine` combines the voted SKU/count change, confidence,
   shelf, direction, time, and product weight/shelf calibration. Only confirmed
   results pass through `EventLedger` and `TempCartReducer`.
   Every committed shopping interaction immediately forces a temp-cart snapshot
   and wakes `BackendEventSync` after the confirmed evidence and snapshot are
   durable. It does not wait for a door-close event or final reconciliation.
7. On door close, the gateway waits for both load cells to stabilize, captures
   final inventories, and compares them with the baseline and durable event
   history. Reliable missed interactions are emitted as deterministic confirmed
   reconciliation events. Conflicts become unresolved ledger entries and block
   automatic checkout.
8. Confirmed `product_interaction` events are delivered through the existing
   durable outbox. The backend resolves SKU metadata and price, updates its
   persistent `SessionCart`, and broadcasts the existing WebSocket cart update.

Shopping interactions use the `temp_cart.updated` WebSocket contract, including
the backend-priced complete cart, for pickups and returns. Flutter's active
session screen rebuilds on each snapshot; periodic REST reads are a fallback
when the authenticated socket is disconnected. Repeated evidence IDs are ignored
within the session and restored from the ledger on restart. Sensor-fusion mode
always runs HTTP delivery in the background worker, even if legacy synchronous
delivery was requested with `BACKGROUND_SYNC_ENABLED=false`.

The live path logs `INTERACTION_BURST_SUBMITTED`, `INTERACTION_BURST_RESULT`,
`VISION_CANDIDATE`, `FUSION status=CONFIRMED/UNRESOLVED`,
`TEMP_CART_LOCAL_UPDATED`, and `TEMP_CART_SYNC_QUEUED` for hardware tracing.

Session/payment progress uses separate lifecycle messages on the same
authenticated socket. See [Realtime session/payment lifecycle](session-lifecycle-realtime.md)
for state transitions, payloads, recovery, and Flutter navigation. This does
not change baseline, interaction inference, cart voting, or final reconciliation.

A raw `DOOR: closed` signal triggers checkout only after the same session has
observed `DOOR: open`. Earlier close signals log
`DOOR_CLOSE_IGNORED_BEFORE_OPEN` and leave the session available for shopping.
The real open observation is persisted as the vision phase `door_open` and
restored after a Pi restart; backend `shopping` status alone does not prove an
open because it also follows unlock. Console `force_finalize()` remains an
independent path through final reconciliation.

`initial_quantities` is seed/refill/reference data, not a session unlock condition.
Every new session captures the present physical stock and fetches fresh backend
quantities. The existing shelf/SKU mapping selects the backend SKUs to compare.
`BASELINE_INVENTORY_MATCH` logs agreement; `BASELINE_INVENTORY_MISMATCH` logs
detected and backend counts, persists `baseline_invalid`, and keeps unlock
blocked while capture and backend reads retry. Backend failure or missing SKU
rows also blocks unlock and logs `BASELINE_INVENTORY_UNAVAILABLE`. Explicit
backend zero stock permits zero detections; a missing backend row never implies
zero. This comparison applies only to baseline capture, so interaction and final
inventories can reflect changed or empty shelves.

Order finalization continues to decrement cabinet stock and record inventory
movements transactionally and idempotently. For example, customer A's confirmed
Milo pickup changes backend stock from two to one; customer B captures one and
matches that new backend quantity. Payment and checkout behavior are unchanged.

## Recovery

The edge ledger stores baseline/current/final vision state and every fusion
result. On restart, the active backend session is recovered, vision state is
reloaded without replacing or rechecking an accepted baseline against stock
that may have since changed. TempCart is rebuilt from confirmed ledger events, and any confirmed
events not yet owned by the HTTP outbox are queued again. Resolved reconciliation
events link back to their earlier unresolved evidence so they no longer keep the
cart in review-required state.

## Hardware setup

The installed demo defaults to `ACTIVE_SHELVES=shelf_1,shelf_2`. `CAB-DEMO-001`
refill stock is Milo x2/Pepsi x2 on shelf_1, Pocky x1/Nabati x1 only on
shelf_2, with corresponding shelf/slot mappings. The five model labels are unchanged.
TH Milk's label/catalog and historical sessions remain supported, but it has no
installed default shelf or seed stock. See [removal-only deployment](shelf-2-inventory-update.md).
See [Pi two-shelf setup](pi-two-shelf-setup.md) for OS-package/venv migration and
startup validation. Either camera transport can still be configured per shelf.
Only active cameras are constructed; baseline and final jobs, load-cell stability
gates, and inventory reconciliation cover only active shelves. Inactive weight
readings are ignored. The full product calibration and expected-shelf mapping
remain available to sensor fusion, including wrong-shelf detection.

A valid baseline is still mandatory before unlock. Empty, duplicate, or unknown
active shelf IDs fail configuration validation. Explicit `ACTIVE_SHELVES=shelf_1`
still allows single-shelf testing; inactive shelf_2 stock is not part of its baseline.
Change this setting between sessions:
recovery refuses a different active shelf set from a persisted valid baseline
so existing session/cart evidence cannot be silently dropped.

At QR/static-QR session start, if the shelves are not already proven stable, the
gateway requests ESP32 `STATUS`. A finite STATUS weight seeds only the normalized
primary active shelf's latest-sample buffer and timestamp. It neither creates a
WeightEvent nor grants stability. Quiet resampling supplies the usual
`STABLE_WINDOW_SIZE` samples without requiring physical movement, then submits
`VISION_BASELINE_FRAMES` (3) and validates counts against current backend stock.
Mismatch keeps unlock blocked and retries normally. No inactive shelf data is invented.
`expected_initial_weight_g` may be omitted in JSON: it is derived from seed
quantities and the canonical product calibration, never used as an unlock condition.

Either shelf can use either camera type. Each shelf's `SHELF_N_CAMERA_TYPE`
selects `picamera2` (using `SHELF_N_CAMERA_ID`) or `usb`/`v4l2` (using
`SHELF_N_CAMERA_SOURCE`). Defaults are USB for shelf_1 and Picamera2 for
shelf_2. For USB-only shelf_1 testing, use:

```ini
ACTIVE_SHELVES=shelf_1
SHELF_1_CAMERA_TYPE=usb
SHELF_1_CAMERA_SOURCE=/dev/video0
SHELF_1_CAMERA_WIDTH=320
SHELF_1_CAMERA_HEIGHT=240
SHELF_1_CAMERA_FPS=30
VISION_BURST_FRAMES=1
VISION_BASELINE_FRAMES=3
VISION_FINAL_FRAMES=3
```

For Picamera2 on shelf_2, set `SHELF_2_CAMERA_TYPE=picamera2` and
`SHELF_2_CAMERA_ID=0` (or the required CSI camera ID). When both shelves use
the same camera type, assign distinct physical devices or IDs.

USB defaults are 320×240 at 30 FPS through V4L2, with buffer size 1. Equivalent
`SHELF_2_CAMERA_WIDTH`, `SHELF_2_CAMERA_HEIGHT`, and `SHELF_2_CAMERA_FPS` settings
configure shelf_2 independently; these settings do not alter Picamera2 capture.
Startup logs requested and driver-reported dimensions/FPS in `CAMERA_CONFIG`.
Rejected settings or different actual modes log `CAMERA_CONFIG_NOT_ACCEPTED`;
verify that log on the Pi because drivers can negotiate a different mode.

The C270 path is 320×240 BGR → RGB channel view → model-metadata-driven
fit-longest letterbox → contiguous 320×320 RGB → SDK features → the persistent
`.eim` runner. There is no crop or stretch: all 320×240 source pixels remain
unchanged with 40 black rows above and below. When scaled dimensions already
match the source, no `cv2.resize()` is performed. Other camera/model sizes still
use aspect-preserving scaling; other model resize modes retain SDK behavior.

Picamera2 is normally installed from Raspberry Pi OS packages:

```bash
sudo apt install python3-picamera2
```

Install the gateway AI dependencies from
`edge/pi_gateway/requirements-ai.txt`. Camera availability, CSI configuration,
V4L2 device naming, exposure, physical ROI, and model performance must be
validated on the target Raspberry Pi 4.
