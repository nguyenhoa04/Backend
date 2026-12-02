# Smart Grab-and-Go Vending Cabinet

Monorepo for the Smart Grab-and-Go vending system. The FastAPI backend remains
the business source of truth; the Raspberry Pi gateway owns edge sensor fusion
and resilient delivery; ESP32 firmware owns low-level cabinet I/O; and the
Flutter client provides customer and administrator workflows.

## Repository layout

```text
backend/                   FastAPI application, Alembic migrations, and tests
edge/pi_gateway/           Active Raspberry Pi gateway
edge/raspberry_pi_legacy/  Older, disconnected Pi prototype kept for reference
firmware/                  ESP32 firmware Git submodule
mobile/                    Flutter application and tests
deploy/                    systemd units
docs/                      Architecture and operating documentation
scripts/                   Repository-level development and demo utilities
```

The gateway uses concurrent shelf-camera capture and one persistent, serialized
Edge Impulse worker. SensorFusion, EventLedger, durable recovery,
`product_interaction`, TempCart, WebSocket and payment/session logic remain in place.
The current two-shelf hardware mapping and Raspberry Pi OS environment setup are
documented in [Pi two-shelf setup](docs/pi-two-shelf-setup.md).

## Prerequisites

- Python 3.13 for the backend/local test environment; Raspberry Pi OS system
  Python with `--system-site-packages` for the Pi/Picamera2 deployment
- Flutter/Dart compatible with `mobile/pubspec.yaml`
- Docker with Compose (optional)
- ESP-IDF for firmware builds (optional)

## Local setup

Create the shared Python environment at the repository root:

```bash
/opt/homebrew/bin/python3.13 -m venv .venv313
source .venv313/bin/activate
make install
make install-edge
cp .env.example .env
cp edge/pi_gateway/.env.example edge/pi_gateway/.env
```

The backend defaults to `sqlite:///./smart_vending_demo.db`. Repository commands
run it from `backend/`, where the existing development database is stored.

Apply migrations and start the API:

```bash
make migrate
make run
```

Start the gateway after configuring its serial port and device credentials:

```bash
bash scripts/run_pi_gateway.sh
```

Run the Flutter application from its component directory:

```bash
cd mobile
flutter pub get
flutter run
```

## Tests

Run all Python component tests from the monorepo root:

```bash
make test
```

Or run them separately:

```bash
make test-backend
make test-edge
make test-mobile
```

`pytest.ini` limits root test discovery to the backend and active gateway test
suites. Hardware calibration utilities and the legacy Pi scenario runner are
not unit tests and are therefore not collected.

## Docker

The root Compose file builds the backend using `backend/` as its build context:

```bash
docker compose up --build
docker compose --profile redis up --build
```

See [docs/DOCKER.md](docs/DOCKER.md) for deployment details.

## Database migrations and seed data

```bash
make migrate
make migrate-down
make migrate-revision m="describe change"
make migrate-autogenerate m="describe change"
make seed
```

The backend loads configuration from the repository-level `.env` when launched
through the provided scripts or Make targets. Production deployments must set a
strong `SECRET_KEY`, a production `DATABASE_URL`, and cabinet-specific device
credentials. Keep `ALLOW_LEGACY_SHARED_DEVICE_KEY=false` outside isolated legacy
tests.

## Deployment

Template systemd units live in `deploy/systemd/`. Replace
`REPLACE_WITH_PROJECT_DIR` and `REPLACE_WITH_USER` before installation. The
units invoke the repository scripts, which resolve the new component paths.

Key references:

- [Current architecture](docs/CURRENT_ARCHITECTURE.md)
- [Sensor fusion](docs/sensor_fusion_architecture.md)
- [Two-shelf vision architecture](docs/two-shelf-vision-architecture.md)
- [Durable Pi queue](docs/pi-durable-queue.md)
- [Distributed operation](docs/distributed-run.md)
- [API authorization](docs/API_AUTHORIZATION.md)
- [State machines](docs/state-machines.md)
- [PayOS integration and mock tests](docs/payos-wallet-integration.md)
- [PayOS wallet funding and automatic cabinet checkout](docs/payos-wallet-topups.md)
- [Run live PayOS wallet funding on a Mac](docs/payos-live-mac.md)


# Backend:
cd /Users/thanhhoa/Documents/Backend/backend

unset ACADEMIC_DEMO_MODE ACADEMIC_DEMO_INSTANCE_ID RUNTIME_ENVIRONMENT
set -a
source /private/tmp/grab-and-go-registration-e2e-20261021/preview.env
set +a

../.venv/bin/python -m uvicorn main:app \
  --host 0.0.0.0 --port 18000 --workers 1

# Esp32:
idf.py -p /dev/cu.usbserial-0001 build flash monitor

# Pi:
cd ~/smart-vending-v2

BACKEND_BASE_URL=http://192.168.0.104:18000 \
bash scripts/run_pi_gateway.sh
