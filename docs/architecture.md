# Architecture

The cabinet lets a customer scan a QR code, open a door, take products, and pay for what left the shelf. Hardware reports facts. The backend decides whether a session may advance, what the order costs, and whether payment succeeded.

## System context

```mermaid
flowchart LR
  phone[Mobile app]
  pi[Raspberry Pi gateway]
  esp[ESP32 cabinet controller]
  api[FastAPI backend]
  db[(PostgreSQL)]
  payos[payOS]
  sandbox[Local payOS sandbox]

  phone -->|users, wallets, QR, payOS checkout| api
  pi -->|QR session, device events, final cart| api
  pi -->|unlock and door commands| esp
  esp -->|door and weight signals| pi
  api --> db
  api -->|signed payment link and webhook| payos
  api -.->|PAYOS_SANDBOX=true| sandbox
```

The ESP32 never talks to the API. The Pi is the only edge client. Payment outcome is decided only after the backend accepts a wallet debit or a verified payOS webhook.

## Request path

```mermaid
flowchart TD
  client[HTTP client] --> router[Router]
  router --> schema[Pydantic request schema]
  schema --> service[Service]
  service --> repo[Repository]
  repo --> model[SQLAlchemy model]
  model --> db[(Database)]
  service --> response[Pydantic response schema]
  response --> client
```

Routers stay thin: they translate HTTP status codes and call one service. Services own the rules, including session transitions, wallet balances, and payOS settlement. Repositories only read and write rows. Models do not contain business rules.

## Code layout

```text
app/
  api/v1/endpoints/   HTTP routes
  schemas/            request and response models
  services/           business rules
  repositories/       database access
  models/             tables
  core/               settings and errors
  db/                 engine and model registry
pi_gateway/           Raspberry Pi process
esp32_hardware/       cabinet firmware
raspberry_pi/         edge simulation and cart logic
```

`main.py` builds the FastAPI app, creates tables when `AUTO_CREATE_TABLES=true`, and mounts `/api/v1`.

## Data model

```mermaid
erDiagram
  USER ||--o| WALLET : owns
  USER ||--o{ QR_ACCESS_TOKEN : receives
  USER ||--o{ SHOPPING_SESSION : starts
  USER ||--o{ ORDER : places
  CABINET ||--o{ QR_ACCESS_TOKEN : scopes
  CABINET ||--o{ SHOPPING_SESSION : hosts
  CABINET ||--o{ DEVICE_EVENT : reports
  CABINET ||--o{ CABINET_INVENTORY : stocks
  CABINET ||--o{ CABINET_REFILL_LOG : refills
  QR_ACCESS_TOKEN ||--o| SHOPPING_SESSION : opens
  SHOPPING_SESSION ||--o| ORDER : produces
  SHOPPING_SESSION ||--o{ DEVICE_EVENT : records
  ORDER ||--|{ ORDER_ITEM : contains
  ORDER ||--o{ WALLET_TRANSACTION : settles
  ORDER ||--o{ PAYOS_PAYMENT : "pays externally"
  WALLET ||--o{ WALLET_TRANSACTION : records
  WALLET ||--o{ ORDER : "wallet payment"
```

Amounts are decimal VND with two fractional digits, except payOS, which requires a whole-number amount. One shopping session has at most one order. One user has at most one wallet. A cabinet device key is stored only as a hash. The plain key is returned once, from credential rotation.

## Session, order, and payment states

A QR session is created already `authorized`. `created` exists on the enum and is not used by the QR entrypoint.

```mermaid
stateDiagram-v2
  [*] --> authorized: session created from QR
  authorized --> unlocked: unlock_sent
  authorized --> shopping: door_opened
  authorized --> failed: unlock_failed
  unlocked --> shopping: door_opened
  unlocked --> failed: unlock_failed
  shopping --> pending_checkout: door_closed
  pending_checkout --> completed: payment succeeds
```

`cart_ready` does not change the status. It is accepted only while the session is `pending_checkout`, and cart finalization refuses to run until that event exists. The enum also contains `created` and `cancelled`. The QR entrypoint does not use them.

```mermaid
stateDiagram-v2
  [*] --> confirmed: order created from cart
  confirmed --> completed: wallet debit or verified payOS payment
  completed --> cancelled: wallet refund
```

Order payment status moves separately:

```mermaid
stateDiagram-v2
  [*] --> unpaid
  unpaid --> paid: successful payment
  unpaid --> failed: wallet balance too low
  failed --> paid: a later payment succeeds
  paid --> refunded: wallet refund
```

A payOS link has its own status (`PENDING`, `PAID`, `CANCELLED`, `EXPIRED`, `UNDERPAID`, `FAILED`, `AMOUNT_MISMATCH`). The order becomes `paid` only when the link is fulfilled. An amount mismatch is stored on the link and does not complete the order.

## Authentication today

JWT is not implemented. Login returns the user record and does not issue a token.

| Caller | Header | Rule |
| --- | --- | --- |
| Admin inventory | `X-User-Id` | The user must exist and have role `admin` |
| Raspberry Pi | `X-Device-Code` and `X-Device-Key` | The key must match the hash stored for that cabinet |
| Raspberry Pi, demo | `X-Device-Key` | Must equal `PI_SHARED_API_KEY` when no device code is sent |
| Wallet payment and refund | `Idempotency-Key` | Optional. Replays return the original ledger row |
| Cart finalization and order create | `Idempotency-Key` | Optional. Replays return the original order |

Device-bound calls are session creation from a QR token, device events, and cart finalization.

## Configuration

Settings load from the environment and from `.env`.

| Variable | Role |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy URL. PostgreSQL in production, SQLite is used by the local demo |
| `PI_SHARED_API_KEY` | Shared demo key for a Pi that has not rotated cabinet credentials |
| `QR_TOKEN_TTL_MINUTES` | Lifetime of an access QR. Default 5 |
| `AUTO_CREATE_TABLES` | Create tables on startup. Use Alembic and set this false before production |
| `PAYOS_CLIENT_ID`, `PAYOS_API_KEY`, `PAYOS_CHECKSUM_KEY` | Payment channel credentials from my.payos.vn |
| `PAYOS_RETURN_URL`, `PAYOS_CANCEL_URL` | Absolute http(s) URLs payOS opens after checkout |
| `PAYOS_DESCRIPTION_MAX_LENGTH` | Transfer description length. payOS allows 25, or 9 when the bank account is not linked |
| `PAYOS_SANDBOX` | When true, and `PAYOS_BASE_URL` is empty, the client uses `http://127.0.0.1:8787` |
| `PAYOS_BASE_URL` | Override the merchant API. The local sandbox listens on port 8787 |

payOS does not provide a hosted sandbox. `make payos-sandbox` runs a local server that checks the same HMAC-SHA256 signatures as the live API.
