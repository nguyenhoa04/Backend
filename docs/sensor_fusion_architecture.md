# Smart Vending Sensor-Fusion Architecture

> Canonical technical description of the current sensor-fusion runtime. The
> implementation in `edge/pi_gateway/`, backend services, migrations and Flutter
> client remains authoritative if this document falls behind.
> See `docs/two-shelf-vision-architecture.md` for the final camera scheduling,
> session baseline, and door-close reconciliation design.

## Runtime architecture

```text
Pi Camera V2 -> Picamera2FrameSource -> LatestFrameBuffer --+
                                                            +-> one queued persistent
Logitech C270 -> UsbCameraFrameSource -> LatestFrameBuffer --+   Edge Impulse worker
                                                                -> voted shelf inventory
                                                                -> VisionCandidate ------+
                                                                                          |
ESP32/HX711 x2 -> UART -> WeightEventDetector -> shelf WeightEvent -----------------------+
                                                                            |
ProductCatalog + ShelfConfiguration ----------------------------------------+
                                                                            v
                                                                  SensorFusionEngine
                                                    CONFIRMED | WRONG_SHELF | UNRESOLVED
                                                                            |
                                                                    SQLite EventLedger
                                                                            |
                                                                     TempCartReducer
                                                                            |
                                                                durable BackendClient queue
                                                                            |
                                                                  FastAPI product_interaction
                                                                            |
                                                        persistent SessionCart + WebSocket
                                                                            |
                                                                        Flutter UI
```

Camera capture, queued inference, UART processing, and backend delivery run
independently. Each `LatestFrameBuffer` is a one-slot buffer. The `.eim` is loaded once
and both shelves serialize baseline, event-burst, and final-inventory work through the
same inference thread. Backend HTTP delivery runs in `BackendEventSync`; loss of network
does not stop camera capture, inference, or UART processing.

Raw detections, object disappearance, and raw HX711 samples never mutate the cart.
Only a `CONFIRMED` `FusionResult` is reduced into `TempCart`. `UNRESOLVED` results are
persisted for review and block automatic checkout by default.

Inference runs on the Pi. There is no backend/server inference path and no MQTT
transport in the current system. Pi/backend delivery uses HTTP; backend/Flutter cart
push uses an authenticated WebSocket with REST fallback.

## Product and shelf configuration

The canonical Pi catalog is `edge/pi_gateway/product_catalog.py`. Edge Impulse class names
are model-boundary identifiers and are mapped there to stable business SKUs:

| Edge Impulse class | Canonical SKU | Weight | Shelf |
| --- | --- | ---: | --- |
| `th_milk` | `th_true_milk_110ml` (retained label/catalog) | 113 g | Not installed |
| `milo` | `milo_180ml` | 190 g | `shelf_1` |
| `pepsi` | `pepsi_can_330ml` | 335 g | `shelf_1` |
| `pocky` | `pocky_strawberry_38g` | 48 g | `shelf_2` |
| `nabati` | `nabati_cheese_50g` | 52 g | `shelf_2` |

The installed `CAB-DEMO-001` demo uses `ACTIVE_SHELVES=shelf_1,shelf_2`, stocked with
Milo x2/Pepsi x2 on shelf_1 and Pocky x1/Nabati x1 on shelf_2 (TH Milk removed).
Calibration-derived seed weight is reference data;
the unlock gate compares each session's vision baseline with current backend stock.

`ProductCatalog.resolve_product()` is the single normalization path and accepts either
an AI class (for example, `milo`) or a canonical SKU (`milo_180ml`). Fusion resolves
the vision identifier before shelf and weight validation. Confirmed and recognized
unresolved results carry the canonical SKU. Shelf configuration, fusion results,
`TempCart`, backend and inventory records, and Flutter all continue to use canonical
SKUs; the short class name exists only at the vision/model boundary.

Shelf-to-SKU mapping and normalized polygons live in one deploy-time JSON file; start
from `edge/pi_gateway/shelf_config.example.json`. Changing shelf placement requires updating
configuration, not retraining or renaming Edge Impulse classes.

## Interaction flows

### PICKUP

The tracker must observe `shelf -> transition -> gate -> outside`. The selected stable
vision label (resolved through the product catalog), source shelf, negative stable
weight event, time window, and configured weight tolerance must all agree. Fusion then
persists `CONFIRMED/PICKUP` with the canonical SKU, increments the derived cart, and
queues the normalized backend event.

### RETURN

The tracker must observe `outside -> gate -> transition -> shelf`. A positive weight
event on the destination shelf must agree with the vision SKU weight. The confirmed
event decrements the cart without allowing a negative quantity.

### WRONG_SHELF

A confirmed return to a shelf different from the catalog shelf has
`placement_status=WRONG_SHELF`, with both `destination_shelf` and `expected_shelf`.
Commerce and physical state remain separate: the product is removed from the cart while
the wrong placement remains visible in the event ledger/backend event payload.

### UNRESOLVED

Missing, ambiguous, stale, or conflicting evidence produces `UNRESOLVED`. Weight never
selects between Pocky and Nabati. The event is logged and stored locally but does not
change cart or backend commerce state.

Unresolved results remain in the Pi `EventLedger`; they are not sent as backend
`product_interaction` events. A current fusion result represents one item. Simultaneous
multi-item actions are not yet decomposed into quantities and must not be inferred from
weight alone.

## Product interaction event contract

Only a confirmed result is queued to `POST /api/v1/device-events`. Its envelope uses:

```json
{
  "event_type": "product_interaction",
  "correlation_id": "<fusion-event-id>",
  "payload_json": {
    "event_id": "<fusion-event-id>",
    "action": "PICKUP",
    "status": "CONFIRMED",
    "sku_id": "pepsi_can_330ml",
    "track_id": 27,
    "source_shelf": "shelf_1",
    "destination_shelf": null,
    "expected_shelf": "shelf_1",
    "placement_status": "CORRECT",
    "vision_confidence": 0.93,
    "weight_delta_g": -335.0,
    "expected_weight_g": 335.0,
    "weight_match_score": 0.93,
    "timestamp_monotonic": 123.4,
    "evidence": {}
  }
}
```

The backend accepts this event only for `shopping` or `pending_checkout` sessions and
only `status=CONFIRMED` may mutate the persistent cart. Product and cabinet inventory
are resolved again on the backend. `(cabinet_id, correlation_id)` is unique, and the Pi
uses `product-event:<fusion-event-id>` as the request idempotency key.

## Weight calibration

1. Empty/stock each shelf in its real mechanical configuration and let readings settle.
2. Run `edge/pi_gateway/scripts/calibrate_shelf.py` to collect repeated measurements.
3. Measure at least 20 pickup/return cycles per SKU on the intended shelf.
4. Record mean, standard deviation, min, max, and sample count in product calibration
   fields. Set `weight_tolerance_grams` from observed distributions plus loadcell drift.
5. Tune `STABLE_WINDOW_SIZE`, `STABLE_MAX_SPREAD_G`, `WEIGHT_SETTLING_TIME_MS`, and
   `MIN_SIGNIFICANT_DELTA_G` in `.env`; do not add SKU branches to fusion logic.
6. Re-run `edge/pi_gateway/tests/test_sensor_fusion_pipeline.py` after calibration changes.

## ROI, gate, and product-zone calibration

1. Set `AI_PREVIEW_ENABLED=true` and inspect the Edge Impulse cropped coordinate space.
2. Copy `edge/pi_gateway/shelf_config.example.json` to the deployed path.
3. Draw non-overlapping normalized shelf ROIs, then transition and gate ROIs in physical
   travel order. Leave the area beyond the gate as outside.
4. Optionally calibrate product zones inside each shelf. They are supporting evidence;
   they never replace AI identity.
5. Exercise each product slowly in both directions and inspect `TRACK`,
   `VISION_CANDIDATE`, `WEIGHT_EVENT`, and `FUSION` logs.

## Raspberry Pi setup and test

```bash
cd edge/pi_gateway
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-ai.txt
cp .env.example .env
cp shelf_config.example.json shelf_config.json
```

Set the model path, camera index, serial port, backend URL/device credentials, config
paths, and ledger/queue paths in `.env`. The deployed `.eim` must expose exactly the five
AI classes `th_milk`, `milo`, `pepsi`, `pocky`, and `nabati`. Verify the C270
independently, then run:

```bash
python app.py
```

For HX711, confirm ESP32 UART produces both `SHELF_1` and `SHELF_2` readings, then test
noise, one pickup, one return, and a cross-shelf return. Do not calibrate while a user
session is active.

## Backend, database, WebSocket, and Flutter

Apply migrations and seed the configured cabinet inventory:

```bash
make migrate
make seed
```

The Pi reuses `POST /api/v1/device-events` with `event_type=product_interaction` and the
fusion `event_id` as the correlation, ledger and outbox identity. The backend applies a
confirmed event transactionally to persistent `SessionCart`, then broadcasts
`cart.updated` on `/api/v1/ws/sessions/{session_id}/temp-cart`. Flutter accepts the new
message while preserving its REST fallback and navigation.

Lifecycle events still control the session: `unlock_sent` starts shopping,
`door_closed` enters `pending_checkout`, late confirmed interactions may reconcile the
cart in that state, and `cart_ready` precedes finalization. An unresolved edge event
blocks finalization before `cart_ready` is sent.

## Durability and restart recovery

The edge ledger and HTTP outbox solve different failures:

- `EventLedger` stores every fusion result. Confirmed entries rebuild `TempCart` in
  sequence; unresolved entries restore the review count.
- `DurableQueue` stores backend-bound HTTP requests and acknowledgements.
- `BackendEventSync` drains the outbox in a background thread when enabled. With
  background sync disabled, the controller drains it during bootstrap and polling.

On restart the gateway recovers `shopping`, `unlocked`, or `pending_checkout` context
from `/api/v1/device/current-session`, replays the session ledger, requeues confirmed
ledger entries that never reached the outbox, and resets weight detection from the
latest known shelf readings. Backend correlation and idempotency checks make replay
safe. This recovery does not resolve ambiguous evidence automatically.

## Diagnostics

Set `LOG_LEVEL=INFO` for interaction-level structured logs; use `DEBUG` only during
calibration. Raw frames are not logged. `VisionRunner.metrics()` exposes inference time,
camera FPS, inference FPS, and active tracks. `EdgeEventProcessor.metrics` exposes
vision, weight, confirmed, unresolved, wrong-shelf, and sync-failure counters.

Inspect the ledger without modifying it:

```bash
sqlite3 /home/pi/data/edge_event_ledger.db \
  "select sequence_no,event_id,session_id,action,status,sku_id,placement_status,sync_status from fusion_event_ledger order by sequence_no;"
```

Inspect the durable HTTP queue:

```bash
sqlite3 /path/to/pi_gateway_queue.db \
  "select id,method,endpoint,status,attempt_count,idempotency_key from outbox_queue order by id;"
```

Run automated verification from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv313/bin/python -m pytest -q -p no:cacheprovider backend/tests edge/pi_gateway/tests
```

Hardware-dependent behavior still requires calibration on the actual C270 field of view,
cabinet lighting, shelf mechanics, HX711 sample rate, and installed loadcells.
