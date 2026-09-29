# Smart Grab-and-Go Vending Cabinet

Monorepo for the Smart Grab-and-Go Vending Cabinet IoT project.

```text
backend/                     FastAPI backend (source of truth for users, wallets, sessions, orders, payments)
edge/
  pi_gateway/                Raspberry Pi gateway: UART bridge to ESP32, temp cart inference, backend sync
  simulator/                 Fake ESP32 + webcam relay + test UI that runs the real pi_gateway in Docker
  tools/mock_pi_simulator.py Drives a full session against a real backend without Pi/ESP32 hardware
firmware/
  esp32_smart_cabinet/       ESP-IDF firmware: lock relay, HX711 load cells, UART to the Pi
mobile/                      Flutter app for customers and admins
deploy/systemd/              systemd units for the backend and the Pi gateway
docs/                        Cross-component guides (demo flow, distributed run, Pi integration contract)
scripts/                     Launch scripts used by the systemd units
```

## Quick start

| Component | Where to start |
|-----------|----------------|
| Backend   | [`backend/README.md`](backend/README.md): `cd backend && make install && make run` |
| Pi gateway | [`docs/distributed-run.md`](docs/distributed-run.md): `bash scripts/run_pi_gateway.sh` |
| ESP32 firmware | [`firmware/esp32_smart_cabinet/README.md`](firmware/esp32_smart_cabinet/README.md) |
| Mobile app | [`mobile/README.md`](mobile/README.md) |

### Run everything in Docker (no hardware)

```bash
docker compose up --build
```

- Test UI: http://localhost:8088. Camera with live detection boxes, the gateway's cart, the customer flow, the cabinet hardware and live gateway logs. **Run scenario** does a full purchase from the load cell.
- Camera testing: put `drink_v2.eim` in `edge/pi_gateway/models/` (git-ignored), click **Start camera**, scan a QR and hold drinks in view. The browser webcam is relayed into the gateway, which runs the model exactly as on the Pi. The cart can come from the camera or the load cell (switch in the Cart panel).
- Backend API: http://localhost:8000/docs
- The `pi` service is an arm64 Debian Bookworm container, like Raspberry Pi OS. It runs the unmodified `edge/pi_gateway` against a simulated ESP32 on a virtual serial port (`edge/simulator/`). On Apple Silicon it runs natively; x86 hosts emulate it.
- Ports can be changed with `SIM_UI_PORT` and `BACKEND_PORT`. `docker compose down -v` resets the database.
- The database schema comes from the Alembic migrations. A volume created before that switch (tables made by `AUTO_CREATE_TABLES`) needs one `docker compose down -v`; the backend container tells you if so.

## Responsibilities

- **ESP32** handles only low-level cabinet hardware control.
- **Raspberry Pi** is the edge gateway: it relays QR validation, device events, and the final cart.
- **Backend** owns business logic, payment outcome, and session completion.
