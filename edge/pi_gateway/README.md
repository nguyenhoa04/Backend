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

## Test

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

No hardware is needed. To drive a full session against a real backend without a Pi,
use `edge/tools/mock_pi_simulator.py`.
