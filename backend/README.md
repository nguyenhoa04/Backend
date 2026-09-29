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
backend/
  app/
    api/
      deps.py             DB session, user/admin/device auth dependencies
      error_handlers.py   error envelope; AppError -> HTTP status mapping
      router.py
      v1/
        api.py
        endpoints/        thin routers, one per resource
    core/
      config.py
      exceptions.py       domain errors, each carries its HTTP status code
      security.py         secret hashing (passwords, device keys)
      utils.py            pagination check, UTC helpers, code generation
    db/
      base.py             imports every model so metadata is complete
      session.py
    models/               SQLAlchemy ORM models
    repositories/         data access; BaseRepository gives create/update/get_by_id
    schemas/              Pydantic request/response models
    services/             business logic and transaction boundaries
  migrations/             Alembic
  scripts/                seed + curl demo scripts
  tests/
  main.py
  requirements.txt
  .env.example
```

Errors: services raise `NotFoundError` / `ConflictError` / `BusinessValidationError`.
The global handler turns them into 404 / 409 / 400 responses, so routers only need
their own `try/except` when an endpoint deliberately uses a different status.

## Main Modules

- `users`: user creation, lookup, listing
- `wallets`: wallet creation, top-up, balance
- `wallet_transactions`: immutable financial ledger
- `qr_access`: short-lived single-use QR tokens
- `shopping_sessions`: session lifecycle from QR to completion
- `cabinets`: cabinet registry used by QR and device flows
- `orders`: order creation from final cart
- `payments`: wallet debit and refund
- `device_events`: Raspberry Pi event ingestion and audit trail

## Setup

All commands below run from the `backend/` directory.

### 1. Create a virtual environment

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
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
make run
```

Use `0.0.0.0` when you want a physical phone on the same Wi-Fi network to reach the backend at your LAN IP, for example `http://192.168.68.59:8000`.

## Database Migrations

Alembic is configured in this project for schema versioning.

Create or apply migrations with:

```bash
make migrate
```

Create a new revision after model changes:

```bash
make migrate-revision m="describe change"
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

## Running Tests

```bash
make test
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
make seed   # or: python -m scripts.seed_demo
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

- [`docs/demo-flow.md`](../docs/demo-flow.md)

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
9. Backend executes wallet payment
10. Session is marked `completed` if payment succeeds

A session that will not be paid is closed with `POST /api/v1/sessions/{id}/cancel`
(device auth, body `{"reason": "..."}`): the Pi gateway calls it when the door closes with
nothing taken (`empty_cart`) and, on startup, for sessions a previous run left open
(`gateway_restarted`). Any unpaid order is cancelled with it; paid sessions must be refunded instead.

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
- There is no real payment gateway yet; only internal wallet payments exist.
- Product catalog management is not implemented yet.
- Cabinet management endpoints are intentionally minimal.
- Alembic migration workflow should be formalized before production deployment.
- Auto table creation is enabled for development convenience.

## Extra Docs

- Raspberry Pi contract: [`docs/raspberry-pi-integration.md`](../docs/raspberry-pi-integration.md)
