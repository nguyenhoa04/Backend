# Smart Grab-and-Go Vending Cabinet Backend

FastAPI backend for an IoT graduation project: a Smart Grab-and-Go Vending Cabinet System.

This backend is the source of truth for:

- users
- wallets
- wallet transactions
- QR access
- shopping sessions
- cabinets
- orders
- payments
- refunds
- device events
- finalize-cart flow

ESP32 handles only low-level cabinet hardware control.
Raspberry Pi acts as the gateway / edge device and sends QR validation requests, device events, and final cart data.
The backend owns business logic, payment outcome, and session completion.

## Documentation

- [Documentation index](docs/README.md)
- [Architecture](docs/architecture.md) — system context, layers, and data model
- [Workflows](docs/workflows.md) — shopping, device events, wallet payment, and payOS, in Mermaid
- [API reference](docs/api.md)

## Tech Stack

- Python 3.13
- FastAPI
- PostgreSQL
- SQLAlchemy 2.0
- Alembic
- Pydantic
- Pytest

## Project Structure

```text
app/
  api/
    deps.py
    router.py
    v1/
      api.py
      endpoints/
        users.py
        wallets.py
        qr_access.py
        sessions.py
        orders.py
        payments.py
        device_events.py
  core/
    config.py
    exceptions.py
  db/
    base.py
    session.py
  models/
  repositories/
  schemas/
  services/
docs/
tests/
main.py
requirements.txt
.env.example
```

## Main Modules

- `users`: user creation, lookup, listing
- `wallets`: wallet creation, top-up, balance
- `wallet_transactions`: immutable financial ledger
- `qr_access`: short-lived single-use QR tokens
- `shopping_sessions`: session lifecycle from QR to completion
- `cabinets`: cabinet registry used by QR and device flows
- `orders`: order creation from final cart
- `payments`: wallet debit, wallet refund, and payOS payment links
- `device_events`: Raspberry Pi event ingestion and audit trail

## Setup

### 1. Create a virtual environment

```bash
uv venv .venv313 --python 3.13
source .venv313/bin/activate
```

### 2. Install dependencies

```bash
uv pip install -r requirements.txt
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Update at least:

- `DATABASE_URL`
- `SECRET_KEY`
- `PI_SHARED_API_KEY`

### 4. Run the API

```bash
.venv313/bin/uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Use `0.0.0.0` when you want a physical phone on the same Wi-Fi network to reach the backend at your LAN IP, for example `http://192.168.68.59:8000`.

## Database Migrations

Alembic is configured in this project for schema versioning.

Create or apply migrations with:

```bash
.venv313/bin/alembic upgrade head
```

Create a new revision after model changes:

```bash
.venv313/bin/alembic revision -m "describe change"
```

For a migration-driven workflow, set `AUTO_CREATE_TABLES=false` in `.env`.

## Environment Variables

Example values from `.env.example`:

- `APP_NAME=Smart Grab-and-Go Vending Cabinet System`
- `DEBUG=true`
- `API_V1_PREFIX=/api/v1`
- `DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/smart_vending`
- `SECRET_KEY=replace-with-a-long-random-string`
- `ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `QR_TOKEN_TTL_MINUTES=5`
- `AUTO_CREATE_TABLES=true`
- `DEFAULT_CURRENCY=VND`
- `PAYOS_CLIENT_ID`
- `PAYOS_API_KEY`
- `PAYOS_CHECKSUM_KEY`
- `PAYOS_RETURN_URL`
- `PAYOS_CANCEL_URL`

payOS credentials come from the payment channel on [my.payos.vn](https://my.payos.vn). The checksum key signs payment-link requests and verifies webhooks. `PAYOS_DESCRIPTION_MAX_LENGTH` defaults to 25, which is the payOS maximum; set it to 9 when the receiving bank account is not linked through payOS.

payOS does not host a sandbox. `make payos-sandbox` starts a local payment-link API at `http://127.0.0.1:8787`. Set `PAYOS_SANDBOX=true` and point `PAYOS_BASE_URL` at that server to create links and simulate a successful transfer without moving money.

Order payment links:

```http
POST /api/v1/payments/orders/{order_id}/payos
GET /api/v1/payments/orders/{order_id}/payos
POST /api/v1/payments/orders/{order_id}/payos/cancel
POST /api/v1/payments/payos/webhook
POST /api/v1/payments/payos/webhook/confirm
```

The webhook is the source of truth for a successful bank transfer. Return any 2xx response after the signature check. An order is marked paid only when the signature matches, the result code is `00`, and the amount matches the order. Wallet payment stays available after a payOS link is cancelled. Orders settled by payOS are not refunded back into the internal wallet.

## Running Tests

```bash
.venv313/bin/python -m pytest -q
```

## Common Commands

You can also use the included `Makefile`:

```bash
make run
make test
make compile
make seed
make demo
make migrate
make migrate-down
make migrate-revision m="describe change"
```

## Demo Seed Data

Seed demo cabinets, cabinet-bound Raspberry Pi credentials, a demo user, a wallet, and a wallet balance:

```bash
.venv313/bin/python scripts/seed_demo.py
```

The script prints:

- demo user ID
- demo user email
- cabinet codes
- Raspberry Pi demo API key
- cabinet device codes
- cabinet device keys

## Demo Flow Script

A curl-based end-to-end demo script is available:

```bash
BASE_URL=http://127.0.0.1:8000 \
CABINET_CODE=CAB-DEMO-001 \
DEVICE_CODE=PI-CAB-DEMO-001 \
DEVICE_KEY=<cabinet-device-key> \
scripts/demo_flow.sh
```

Or with the shared demo key:

```bash
BASE_URL=http://127.0.0.1:8000 \
CABINET_CODE=CAB-DEMO-001 \
PI_SHARED_API_KEY=demo-pi-key \
scripts/demo_flow.sh
```

For the Raspberry Pi demo flow with QR generation, session creation, device events, finalize-cart, order lookup, payment, and retry-safe idempotency handling:

```bash
BASE_URL=http://192.168.68.59:8000 \
./scripts/pi_demo_flow.sh
```

The script includes default demo values for:

- `USER_ID=4a8380e2-8381-4410-ad64-a3a6b9499a3f`
- `CABINET_ID=2be8de05-00af-4598-93e5-8e9acd42b39a`
- `CABINET_CODE=CAB-DEMO-001`
- `DEVICE_CODE=PI-CAB-DEMO-001`
- `DEVICE_KEY=demo-pi-key`

You can override any of them at runtime:

```bash
BASE_URL=http://192.168.68.59:8000 \
DEVICE_KEY=demo-pi-key \
RUN_ID=pi-demo-001 \
./scripts/pi_demo_flow.sh
```

Extra walkthrough:

- [`docs/demo-flow.md`](docs/demo-flow.md)

## API Docs

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

## Cabinet Management Endpoints

These endpoints are useful for demo setup and Raspberry Pi registration.

Create cabinet:

```http
POST /api/v1/cabinets
```

Example request:

```json
{
  "cabinet_code": "CAB-DEMO-010",
  "name": "Demo Cabinet 10"
}
```

Example response:

```json
{
  "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  "cabinet_code": "CAB-DEMO-010",
  "name": "Demo Cabinet 10",
  "device_code": "PI-CAB-DEMO-010",
  "status": "active",
  "created_at": "2026-03-22T10:00:00Z",
  "updated_at": "2026-03-22T10:00:00Z"
}
```

Rotate Raspberry Pi credentials:

```http
POST /api/v1/cabinets/{cabinet_id}/rotate-device-credentials
```

Example response:

```json
{
  "cabinet_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  "cabinet_code": "CAB-DEMO-010",
  "device_code": "PI-CAB-DEMO-010",
  "device_api_key": "plain-text-key-returned-once"
}
```

Important:

- `device_api_key` is only returned in the rotate response
- only the hash is stored in the database
- Raspberry Pi should store the rotated key securely

## Main Business Flow

1. Create user
2. Create wallet
3. Top up wallet
4. Generate QR token
5. Create shopping session from QR token
6. Raspberry Pi sends device events:
   - `unlock_sent`
   - `door_opened`
   - `door_closed`
   - `cart_ready`
7. Raspberry Pi submits final cart
8. Backend creates order
9. Backend settles the order with the internal wallet or a payOS payment link
10. Session is marked `completed` if payment succeeds

## API Groups

- `Users`
- `Cabinets`
- `Wallets`
- `QR Access`
- `Shopping Sessions`
- `Device Events`
- `Orders`
- `Payments`

## Demo Notes

- For demo purposes, the backend currently uses an internal wallet only.
- Raspberry Pi should call session, device-event, and finalize-cart endpoints only.
- ESP32 should not contain payment logic.
- Payment outcome is decided only by the backend.

## Design Decisions

- Routers stay thin.
- Services contain business logic.
- Repositories contain database access only.
- ORM models do not contain business logic.
- QR tokens are short-lived and single-use.
- One order is allowed per shopping session by default.
- Device events are accepted only through explicit session-state transitions.
- Session completion happens only after successful payment.

## Known Limitations

- Mobile authentication and JWT flow are not implemented yet.
- Raspberry Pi can use a shared demo API key or cabinet-bound device credentials.
- Preferred device auth for demo integration is `X-Device-Code` + `X-Device-Key`.
- Finalize-cart supports `Idempotency-Key` for safe retries.
- payOS is the bank-transfer gateway. Wallet top-up is still an internal ledger operation.
- Product catalog management is not implemented yet.
- Cabinet management endpoints are intentionally minimal.
- Alembic migration workflow should be formalized before production deployment.
- Auto table creation is enabled for development convenience.

## Extra Docs

- Raspberry Pi contract: [`docs/raspberry-pi-integration.md`](docs/raspberry-pi-integration.md)
