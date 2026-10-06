# Distributed Run Guide

This guide matches the deployment model:

- Raspberry Pi: `gateway + latest-frame Edge Impulse inference + motion tracking + sensor fusion + durable delivery`
- Laptop / server / VPS: `FastAPI backend`
- Phone: `Flutter app`
- ESP32: `separate firmware`

## 1. Architecture

### Raspberry Pi

Run only:

- `edge/pi_gateway/app.py`

This single process already contains:

- gateway logic
- UART reader
- latest-frame camera capture and Edge Impulse inference
- `ProductMotionTracker` and shelf/load-cell sensor fusion
- event ledger, temporary cart reducer, and durable backend queue

### Backend host

Run only:

- `backend/main.py` via Uvicorn

### Phone

Run only:

- `mobile/`

### ESP32

Run only:

- the cabinet firmware that talks to the Pi over UART

## 2. Run backend on laptop / server / VPS

Clone the repo, then:

```bash
cd ~/Backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
```

Update `.env`:

```env
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/smart_vending
SECRET_KEY=replace-with-a-long-random-secret
ALLOW_LEGACY_SHARED_DEVICE_KEY=false
AUTO_CREATE_TABLES=false
```

Apply database migrations before starting the backend:

```bash
cd ~/Backend/backend
source ../.venv/bin/activate
alembic upgrade head
```

Start the backend:

```bash
cd ~/Backend
bash scripts/run_backend_remote.sh
```

If you want demo data:

```bash
cd ~/Backend
source .venv/bin/activate
make seed
```

The backend must be reachable from both the Raspberry Pi and the phone.
Examples:

- same Wi-Fi: `http://192.168.0.102:8000`
- VPS: `http://your-server-ip:8000`
- domain: `https://api.example.com`

## 3. Run Raspberry Pi gateway

On a fresh Pi deployment (for an existing venv, use the explicit migration flow
in [Pi two-shelf setup](pi-two-shelf-setup.md); preserve existing `.env` secrets):

```bash
cd ~/smart-vending-v2
sudo apt install python3-picamera2 python3-venv v4l-utils portaudio19-dev
/usr/bin/python3 scripts/setup_pi_gateway.py
source .venv/bin/activate
pip install -r edge/pi_gateway/requirements.txt -r edge/pi_gateway/requirements-ai.txt
cp edge/pi_gateway/.env.example edge/pi_gateway/.env
cp edge/pi_gateway/shelf_config.example.json edge/pi_gateway/shelf_config.json
```

Update `edge/pi_gateway/.env`:

```env
BACKEND_BASE_URL=http://192.168.0.102:8000
CABINET_CODE=CAB-DEMO-001
DEVICE_CODE=PI-CAB-DEMO-001
DEVICE_KEY=demo-key-cab-demo-001
SERIAL_PORT=/dev/ttyUSB0
BAUD_RATE=115200
LOG_LEVEL=INFO
AI_FUSION_ENABLED=true
ACTIVE_SHELVES=shelf_1,shelf_2
EIM_MODEL_PATH=/home/pi/models/products.eim
SHELF_1_CAMERA_TYPE=usb
SHELF_1_CAMERA_SOURCE=/dev/video0
SHELF_1_CAMERA_WIDTH=320
SHELF_1_CAMERA_HEIGHT=240
SHELF_1_CAMERA_FPS=30
SHELF_2_CAMERA_TYPE=picamera2
SHELF_2_CAMERA_ID=0
VISION_BURST_FRAMES=1
VISION_BASELINE_FRAMES=3
VISION_FINAL_FRAMES=3
SENSOR_FUSION_ENABLED=true
SHELF_CONFIG_PATH=shelf_config.json
EVENT_LEDGER_DB_PATH=/home/pi/data/edge_event_ledger.db
BACKGROUND_SYNC_ENABLED=true
```

Current `CAB-DEMO-001`: shelf 1 contains Milo x2 and Pepsi x2; shelf 2 contains
Pocky x1 and Nabati x1 only (TH Milk removed). Shelf 1 uses the C270 USB `/dev/video0`;
shelf 2 uses IMX708 Wide CSI through Picamera2 camera 0, never `/dev/video2`.
Merge the current `edge/pi_gateway/shelf_config.example.json` quantities into the
configured JSON, preserving valid custom ROIs/zones. Do not overwrite deployed
`.env` credentials. Existing isolated venvs need explicit migration, not pip
Picamera2 installation; follow [Pi two-shelf setup](pi-two-shelf-setup.md).
Between sessions, explicitly refill/reconfigure just this backend cabinet:

```bash
cd backend
../.venv313/bin/python ../scripts/seed_demo.py --inventory-only CAB-DEMO-001
```

This removes obsolete demo stock/slots while preserving products, movement history,
orders and accounts. It refuses an active session. Do not reseed between customers
unless physically refilling: successful purchases reduce authoritative backend stock,
and the next session captures a new baseline against that stock.
STATUS seeds quiet resampling at authorization; no product movement is needed to
start baseline vision on the primary shelf. Shelf 2 also needs its own real UART
weight data; both must be stable and baseline-valid before unlock. See
[Pi two-shelf setup](pi-two-shelf-setup.md) for migration and expected logs.

Start the Pi process:

```bash
cd ~/smart-vending-v2
bash scripts/run_pi_gateway.sh
```

Notes:

- `BACKEND_BASE_URL` must point to the remote backend, not to the Pi itself.
- `DEVICE_KEY` should match the cabinet/device credentials stored in the backend.
- `SERIAL_PORT` is commonly `/dev/ttyUSB0` or `/dev/ttyACM0`.
- `EIM_MODEL_PATH` must point to the deployed Edge Impulse `.eim` model.
- Keep the model labels, `AI_CLASS_TO_SKU`, and shelf configuration synchronized with the backend catalog.
- The current firmware and shelf configuration use `SHELF_1` and `SHELF_2`.

Check the serial port:

```bash
ls /dev/ttyUSB* /dev/ttyACM*
```

If serial permission is denied:

```bash
sudo usermod -aG dialout $USER
```

Then log out and back in.

## 4. Run the Flutter app on the phone

From the Flutter project:

```bash
cd ~/Backend/mobile
flutter pub get
flutter run --dart-define=BASE_URL=http://192.168.0.102:8000
```

The app also has runtime backend URL configuration in the login flow, so the phone can be pointed at another backend later.

## 5. Request flow

1. The phone scans the cabinet's static QR and requests an unlock from the backend.
2. The Pi polls `GET /api/v1/device/pending-unlock`, receives the authorized session, and unlocks through the ESP32.
3. The camera publishes only its latest frame; Edge Impulse returns all detections for that frame.
4. `ProductMotionTracker` assigns tracks, votes on labels, applies ROI/gate rules, and emits pickup/return candidates.
5. ESP32 sends door events and two-shelf weight readings over UART.
6. Sensor fusion combines product identity, shelf, weight delta, and timing.
7. Confirmed results enter the ledger, update the Pi temporary cart, and are durably queued as `product_interaction` events. Unresolved results stay local and block finalization.
8. The backend applies each confirmed interaction idempotently and broadcasts cart updates over WebSocket; Flutter has a REST fallback.
9. After the door closes and evidence settles, the Pi sends `cart_ready` and finalizes the reconciled cart.
10. The backend creates the order and handles payment state.

The dynamic QR endpoint remains as a compatibility path. MQTT and server-side inference are not part of the current runtime.

## 6. Optional: run as services

Two systemd unit templates are included:

- `deploy/systemd/smart-vending-backend.service`
- `deploy/systemd/smart-vending-pi-gateway.service`

Replace:

- `REPLACE_WITH_USER`
- `REPLACE_WITH_PROJECT_DIR`

Example project directory:

```text
/home/pi/Backend
```

Install on the target machine:

```bash
sudo cp deploy/systemd/smart-vending-*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable smart-vending-backend.service
sudo systemctl enable smart-vending-pi-gateway.service
```

Start only the service that belongs on that machine:

- backend host: `sudo systemctl start smart-vending-backend.service`
- Raspberry Pi: `sudo systemctl start smart-vending-pi-gateway.service`

Check logs:

```bash
sudo journalctl -u smart-vending-backend.service -f
sudo journalctl -u smart-vending-pi-gateway.service -f
```
