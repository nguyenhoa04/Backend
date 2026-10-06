# Single-shelf hardware demo

This is an **optional compatibility mode**, not the default installed layout.
For the current two-shelf setup see [Pi two-shelf setup](pi-two-shelf-setup.md).
Use `ACTIVE_SHELVES=shelf_1`. Shelf 1 contains only `milo_180ml: 2` and
`pepsi_can_330ml: 2`. Shelf 2 is inactive: no camera jobs, stability waits or fake
load-cell readings. Enabling both shelves still requires physically provisioning
and stocking shelf 2 in the backend; no code changes are needed.

Deploy the current `edge/pi_gateway/shelf_config.example.json` as `shelf_config.json`
and set `SHELF_CONFIG_PATH` accordingly. The model's five labels are unchanged.
Milo calibration remains 190 g / 12 g tolerance; Pepsi uses the existing Pi
calibration of 335 g / 20 g tolerance, now also used by backend demo seeding.
The seed weight is computed from quantity × calibration (currently 1050 g), not
hard-coded in JSON. It is reference/refill data, not the dynamic baseline gate.

For an explicitly refilled cabinet, run from `backend/`:

```bash
../.venv313/bin/python ../scripts/seed_demo.py --inventory-only CAB-DEMO-001
```

The current seed stocks **four installed products** across both shelves (Milo,
Pepsi, Nabati and Pocky; TH Milk is no longer installed), keeps
product/order/movement history, and refuses active sessions. The device inventory
API returns the four installed SKUs after the explicit layout update; single-shelf baseline capture requests only shelf_1's
Milo/Pepsi mapping and ignores inactive shelf_2. Do not refill/reset backend stock
for every customer: checkout updates it and the next baseline uses current stock.

## Automatic startup without touching products

1. QR/static-QR authorizes a session; gateway requests `STATUS` if stability is missing.
2. `STATUS: ...; weight=<finite number>` seeds the primary active shelf buffer.
   It does not feed a WeightEvent or declare the shelf stable from one sample.
3. Existing quiet resampling collects `STABLE_WINDOW_SIZE` samples (default 5,
   at `WEIGHT_STABILITY_RESAMPLE_SECONDS`, default 0.25 s).
4. The first plateau establishes a weight reference without a product interaction.
5. One persistent model worker runs the normal three-frame baseline, then current
   backend inventory is fetched asynchronously. Matching counts are persisted
   before `UNLOCK`. A mismatch/invalid inference blocks unlock and retries.

Expected gateway log/command sequence (weight depends on actual tare/calibration):

```text
Pending unlock detected | session=<id>
UART -> ESP32 | STATUS
STATUS_WEIGHT_SEEDED shelf=shelf_1 weight_g=<measured weight>
WEIGHT_BASELINE shelf=shelf_1 weight_g=<measured weight>
BASELINE_AUTO_TRIGGERED session=<id> shelf=shelf_1
INFERENCE_TIMING shelf=shelf_1 purpose=baseline ... frames=3 ...
BASELINE_INVENTORY_MATCH session=<id> shelf=shelf_1 detected={'milo_180ml': 2, 'pepsi_can_330ml': 2} backend={'milo_180ml': 2, 'pepsi_can_330ml': 2}
UART -> ESP32 | UNLOCK
```

There must be no `WEIGHT_EVENT`, speculative interaction burst or cart mutation
during unchanged-weight initialization. `BASELINE_INVENTORY_MISMATCH` instead of
`MATCH` means unlock stays blocked. A restart reuses an accepted durable session
baseline rather than replacing it with seed quantities.

Hardware verification still required: STATUS reply includes the primary shelf's
current weight, stable/noisy/tared load-cell samples behave correctly, camera
voting sees both products, mismatches block unlock, and a subsequent real pickup
retains speculative inference/fusion/realtime cart behavior.

## Changed files and validation

Files touched for this demo/startup change (pre-existing unrelated edits retained):

- `edge/pi_gateway/.env.example`
- `edge/pi_gateway/config.py`
- `edge/pi_gateway/shelf_config.py`
- `edge/pi_gateway/shelf_config.example.json`
- `edge/pi_gateway/session_controller.py`
- `backend/app/core/demo_product_catalog.py`
- `scripts/seed_demo.py`
- `backend/smart_vending_demo.db` (scoped local CAB-DEMO-001 refill/layout update)
- `backend/tests/test_single_shelf_demo.py`
- `backend/tests/test_session_cart_realtime.py`
- `edge/pi_gateway/tests/test_demo_baseline_startup.py`
- `edge/pi_gateway/tests/legacy_shelf_layout.py`
- `edge/pi_gateway/tests/test_camera_latency.py`
- `edge/pi_gateway/tests/test_interaction_bundles.py`
- `edge/pi_gateway/tests/test_live_shopping_path.py`
- `edge/pi_gateway/tests/test_realtime_delivery.py`
- `edge/pi_gateway/tests/test_sensor_fusion_pipeline.py`
- `edge/pi_gateway/tests/test_two_shelf_vision.py`
- `docs/PROJECT_CONTEXT.md`
- `docs/distributed-run.md`
- `docs/sensor_fusion_architecture.md`
- `docs/two-shelf-vision-architecture.md`
- `docs/single-shelf-demo.md`

Generic historical two-shelf tests now use an explicit fixture rather than
depending on the installed demo placement. Twenty new regression cases cover
automatic QR/static-QR baseline startup, invalid/mismatched/invalid STATUS evidence,
normalized/inactive shelf handling, recovery, calibration-derived weight, and
idempotent cabinet-only seed/slot cleanup with retained history.

Validation: full Python suite **478 passed**, Flutter suite **17 passed**, and
`git diff --check` clean. No new environment variables or database migrations.
Camera/load-cell/serial timing on actual Pi hardware is not validated by these tests.
