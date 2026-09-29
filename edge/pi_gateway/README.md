# Raspberry Pi Gateway

Bridges the ESP32 cabinet controller (UART) to the backend API. One process handles
QR-started sessions, unlock, door/weight events, temp-cart inference from load-cell
deltas, and cart finalization.

## Layout

```text
gateway/
  app.py                 entry point: console commands + main poll loop (python -m gateway)
  config.py              Settings loaded from edge/pi_gateway/.env
  session_controller.py  owns the active session; reacts to UART messages; finalize flow
  esp32_bridge.py        serial connection to the ESP32 (auto-reconnect)
  uart_parser.py         "WEIGHT:/DOOR:/LOCK:/RELAY:/STATUS:/ERROR:" lines -> UartMessage
  stable_weight.py       stable-reading window + pickup / put-back detection
  product_catalog.py     SKU weights and tolerance matching
  temp_cart.py           in-memory cart for the current session
  telemetry_service.py   throttled hardware / weight / cart pushes
  backend_client.py      HTTP client with device auth and retries
  models.py              dataclasses and string constants (event types, directions)
  vision.py              optional camera + Edge Impulse .eim object detection (drink_v2.eim)
models/                  .eim model binaries (git-ignored)
tests/                   unit tests with fake ESP32 and fake backend
```

## Run

```bash
cd edge/pi_gateway
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # set BACKEND_BASE_URL, CABINET_CODE, DEVICE_CODE, DEVICE_KEY, SERIAL_PORT
python -m gateway           # or: bash ../../scripts/run_pi_gateway.sh
```

Console commands: `qr <token>`, `status`, `unlock`, `finalize`, `quit`.

## Camera model (drink_v2.eim)

`drink_v2.eim` is an Edge Impulse object detector (int8, 320x320 RGB, YOLOX-style head,
labels `milo`, `nabati`, `pepsi`, `pocky`, `th_milk`, ~2.7 GMAC per frame), built for aarch64.

```bash
sudo apt install -y portaudio19-dev          # the SDK imports pyaudio even for image models
pip install -r requirements-vision.txt
cp /path/to/drink_v2.eim models/ && chmod +x models/drink_v2.eim
# .env: VISION_ENABLED=true (see .env.example for camera / FPS / smoothing settings)
python ../tools/bench_eim.py --model models/drink_v2.eim --camera 0      # measure on the device
```

How it stays real-time on the Pi:
- camera thread keeps only the newest frame; inference never runs on a stale buffered frame
- inference runs on its own thread, only from session start until `VISION_LINGER_SECONDS`
  after the door closes, capped at `VISION_MAX_FPS`; the UART/weight loop never waits on it
- pixels go to the model through its shared-memory input, packed with numpy
  (~10x cheaper than the SDK's per-pixel Python list)
- per-label counts use a median over `VISION_SMOOTHING_FRAMES` frames
- if the camera or model fails to start, the gateway logs it and keeps running on weight only

### How vision updates the cart

With vision running, the **camera decides what is in the cart** and the load cell decides
when to trust it and whether it is plausible (`gateway/vision_cart.py`):

1. **Before view**: the first camera reading after session start, taken while the shelf is
   untouched (weight stable, nothing removed), becomes the baseline count per label.
2. **Settled readings only**: a reading counts only if every frame in its smoothing window was
   captured after the weight settled. While a hand is in the cabinet, bottles are occluded.
3. **Cart = baseline - current** per label, mapped to products via `vision_label` in the
   catalog (`PRODUCT_CATALOG_PATH=products.drink_v2.json`). Put-backs reduce the cart the same way.
4. **Weight check**: the products the camera says were taken must weigh what the shelf lost,
   within `sum(tolerance_grams) + VISION_WEIGHT_SLACK_G`. Otherwise the reading is rejected and
   the last accepted cart stays (occluded bottle, dark frame after the door closes, ...).
   A reading with no detections at all is only accepted if the weight confirms it.
5. After the door closes the gateway waits up to `VISION_FINAL_WAIT_SECONDS` for one more
   settled reading, then finalizes. The note records `cart_source=vision`, what was taken, and
   how many readings were rejected.

`CAMERA_SOURCE` takes a device index (`0`) or a stream URL (MJPEG/RTSP IP camera); the camera
reconnects by itself if it drops. `STATUS_HTTP_PORT=8090` serves a read-only JSON view of the
cart, session and latest detections at `/status` for debugging; the Docker simulator uses both
(it relays the browser webcam as an MJPEG stream).

Weight events never change the cart in vision mode. If vision is disabled or fails to start,
the gateway uses the weight-only cart as before.

**Before using it for real payments:** `products.drink_v2.json` has placeholder prices and
weights. Put the real prices in, and weigh each product on the cabinet's own load cell for
`unit_weight_grams` (tolerance ~= spread across a few units). Without weights the check is skipped.

## Test

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # tests/test_eim_classifier.py also runs when requirements-vision.txt is installed
```

No hardware is needed. To drive a full session against a real backend without a Pi,
use `edge/tools/mock_pi_simulator.py`.
