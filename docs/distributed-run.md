# Distributed Run Guide

This guide matches the deployment model:

- Raspberry Pi: `gateway + UART reader + temp cart inference`
- Laptop / server / VPS: `FastAPI backend`
- Phone: `Flutter app`
- ESP32: `separate firmware`

## 1. Architecture

### Raspberry Pi

Run only:

- `pi_gateway/app.py`

This single process already contains:

- gateway logic
- UART reader
- temporary cart inference
- backend sync

### Backend host

Run only:

- `main.py` via Uvicorn

### Phone

Run only:

- `smart_vending_app`

### ESP32

Run only:

- the cabinet firmware that talks to the Pi over UART

## 2. Run backend on laptop / server / VPS

Clone the repo, then:

```bash
cd ~/Backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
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
cd ~/Backend
source .venv/bin/activate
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
python scripts/seed_demo.py
```

The backend must be reachable from both the Raspberry Pi and the phone.
Examples:

- same Wi-Fi: `http://192.168.0.105:8000`
- VPS: `http://your-server-ip:8000`
- domain: `https://api.example.com`

## 3. Run Raspberry Pi gateway

On the Pi:

```bash
cd ~/Backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r pi_gateway/requirements.txt
cp pi_gateway/.env.example pi_gateway/.env
```

Update `pi_gateway/.env`:

```env
BACKEND_BASE_URL=http://192.168.0.105:8000
CABINET_CODE=CAB-DEMO-001
DEVICE_CODE=PI-CAB-DEMO-001
DEVICE_KEY=demo-key-cab-demo-001
SERIAL_PORT=/dev/ttyUSB0
BAUD_RATE=115200
LOG_LEVEL=INFO
```

Start the Pi process:

```bash
cd ~/Backend
bash scripts/run_pi_gateway.sh
```

Notes:

- `BACKEND_BASE_URL` must point to the remote backend, not to the Pi itself.
- `DEVICE_KEY` should match the cabinet/device credentials stored in the backend.
- `SERIAL_PORT` is commonly `/dev/ttyUSB0` or `/dev/ttyACM0`.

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
cd ~/Backend/smart_vending_app
flutter pub get
flutter run --dart-define=BASE_URL=http://192.168.0.105:8000
```

The app also has runtime backend URL configuration in the login flow, so the phone can be pointed at another backend later.

## 5. Request flow

1. Phone requests a QR token from the backend.
2. Pi scans or receives that QR token.
3. Pi calls `POST /api/v1/sessions/from-qr`.
4. Backend authorizes the session.
5. Pi sends UART commands to ESP32.
6. ESP32 sends door and weight data back to the Pi over UART.
7. Pi infers cart changes locally.
8. Pi sends device events and final cart to the backend.
9. Backend creates the order and handles payment state.
10. Phone reads session and order state from the backend.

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
