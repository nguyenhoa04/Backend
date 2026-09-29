# Smart Grab-and-Go Vending Cabinet

Monorepo for the Smart Grab-and-Go Vending Cabinet IoT project.

```text
backend/                     FastAPI backend (source of truth for users, wallets, sessions, orders, payments)
edge/
  pi_gateway/                Raspberry Pi gateway: UART bridge to ESP32, temp cart inference, backend sync
  pi_prototype/              Earlier Pi prototype + mock simulator (kept for reference / offline demos)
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

## Responsibilities

- **ESP32** handles only low-level cabinet hardware control.
- **Raspberry Pi** is the edge gateway: it relays QR validation, device events, and the final cart.
- **Backend** owns business logic, payment outcome, and session completion.
