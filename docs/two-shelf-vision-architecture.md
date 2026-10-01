# Two-Shelf Vision Architecture

The Raspberry Pi gateway uses one camera and one load cell per shelf:

- `shelf_1`: Raspberry Pi Camera V2 through Picamera2/CSI;
- `shelf_2`: Logitech C270 through OpenCV/V4L2;
- both shelves: independent HX711 readings received from ESP32 over UART;
- one persistent Edge Impulse `ImageImpulseRunner` shared by both shelves.

## Runtime components

`Picamera2FrameSource` and `UsbCameraFrameSource` run independent background
capture threads. Each publishes into a single-slot `LatestFrameBuffer`, so slow
inference never creates a stale frame backlog. `ShelfCameraManager` selects the
buffer for a requested shelf.

`InferenceWorker` owns the only loaded `.eim` runner. Baseline, interaction, and
final-inventory jobs from both shelves enter one FIFO queue. Each job requests
fresh frames captured after that job begins and performs majority voting over
per-frame product counts.

`ShelfVisionCoordinator` owns the active session's baseline, current observed
inventory, pending weight-triggered bursts, and final inventory. It persists
this state in the edge `EventLedger` SQLite database.

## Session sequence

1. The gateway receives an authorized session but does not unlock immediately.
2. Both shelf load cells must report stable readings.
3. Baseline jobs run for both cameras. Invalid, incomplete, unstable, or
   unexpectedly mapped inventory blocks unlock and is retried.
4. A valid baseline is persisted, then `UNLOCK` is sent.
5. During shopping the cameras only capture their latest frames. A stable
   `WeightEvent` selects its own shelf camera and queues a short inference
   burst. Negative deltas become pickup candidates; positive deltas become
   return candidates.
6. `SensorFusionEngine` combines the voted SKU/count change, confidence,
   shelf, direction, time, and product weight/shelf calibration. Only confirmed
   results pass through `EventLedger` and `TempCartReducer`.
7. On door close, the gateway waits for both load cells to stabilize, captures
   final inventories, and compares them with the baseline and durable event
   history. Reliable missed interactions are emitted as deterministic confirmed
   reconciliation events. Conflicts become unresolved ledger entries and block
   automatic checkout.
8. Confirmed `product_interaction` events are delivered through the existing
   durable outbox. The backend resolves SKU metadata and price, updates its
   persistent `SessionCart`, and broadcasts the existing WebSocket cart update.

When an active shelf has configured `initial_quantities`, baseline counts must
match that starting inventory exactly. Missing SKU counts are treated as zero;
unexpected positive counts also fail the check. A mismatch logs detected and
expected quantities, persists `baseline_invalid`, and keeps unlock blocked while
capture retries. This quantity check applies only to baseline capture:
interaction bursts and final inventories can reflect changed or empty shelves.

## Recovery

The edge ledger stores baseline/current/final vision state and every fusion
result. On restart, the active backend session is recovered, vision state is
reloaded, TempCart is rebuilt from confirmed ledger events, and any confirmed
events not yet owned by the HTTP outbox are queued again. Resolved reconciliation
events link back to their earlier unresolved evidence so they no longer keep the
cart in review-required state.

## Hardware setup

`ACTIVE_SHELVES` defaults to `shelf_1,shelf_2`. Set `ACTIVE_SHELVES=shelf_1`
for end-to-end testing with only the CSI camera and its load cell installed.
Only active cameras are constructed; baseline and final jobs, load-cell stability
gates, and inventory reconciliation cover only active shelves. Inactive weight
readings are ignored. The full product calibration and expected-shelf mapping
remain available to sensor fusion, including wrong-shelf detection.

A valid baseline is still mandatory before unlock. Empty, duplicate, or unknown
active shelf IDs fail configuration validation. Restore `shelf_1,shelf_2` to
enable both shelves without code changes. Change this setting between sessions:
recovery refuses a different active shelf set from a persisted valid baseline
so existing session/cart evidence cannot be silently dropped.

Picamera2 is normally installed from Raspberry Pi OS packages:

```bash
sudo apt install python3-picamera2
```

Install the gateway AI dependencies from
`edge/pi_gateway/requirements-ai.txt`. Camera availability, CSI configuration,
V4L2 device naming, exposure, physical ROI, and model performance must be
validated on the target Raspberry Pi 4.
