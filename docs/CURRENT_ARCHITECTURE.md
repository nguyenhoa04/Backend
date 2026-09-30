# Current System Architecture (historical audit)

> This document captures the pre-sensor-fusion implementation. It is retained
> for audit history, not as runtime guidance. See
> `docs/sensor_fusion_architecture.md` for the current design.

This report describes the implementation present in this repository on 2026-09-05. Generated files, dependency directories, build outputs, caches, and IDE artifacts are excluded. Source code and executable configuration are treated as authoritative; documentation is not used to fill implementation gaps.

## 1. Repository structure

| Path | Component | Current responsibility |
|---|---|---|
| `backend/main.py`, `backend/app/` | FastAPI backend | Authentication, cabinet/device administration, shopping-session state, device events and telemetry, final cart/order creation, wallet and payment persistence. `backend/main.py:create_app()` assembles the API and initializes the optional Redis client. |
| `backend/app/api/v1/` | HTTP API layer | Versioned REST routes under `/api/v1`. Route handlers delegate to services and repositories. |
| `backend/app/services/` | Domain/service layer | Session transitions, event processing, telemetry ingestion, order creation, wallet/payment handling, QR access, cabinet inventory, and optional live-cache writes. |
| `backend/app/repositories/` | Persistence access layer | SQLAlchemy queries and writes for users, cabinets, sessions, events, orders, wallets, inventory, telemetry, and idempotency records. |
| `backend/app/models/` | Relational model layer | SQLAlchemy table definitions and enums. There is no product table/model and no persistent mutable-cart table. |
| `backend/app/core/` | Cross-cutting backend infrastructure | Settings, JWT/password/device-key security, Redis client, logging, and middleware-related configuration. |
| `backend/app/db/`, `backend/migrations/` | Database setup and migrations | SQLAlchemy engine/session construction and relational schema migrations. |
| `edge/pi_gateway/` | Raspberry Pi gateway used by the integrated hardware flow | Reads ESP32 UART, detects weight changes, maintains the live cart in memory, forwards events/telemetry/final cart to FastAPI, polls for mobile-created unlock requests, and stores outbound HTTP work in a SQLite outbox. Entry point: `edge/pi_gateway/app.py:main()` (about lines 41-93). |
| `firmware/esp32_node_1/` | ESP32 ESP-IDF firmware | Samples one enabled HX711 shelf, drives a relay lock, emits weight/lock/status text on UART, and receives Pi commands. Main implementation: `firmware/esp32_node_1/main/esp32_node.c`. |
| `mobile/` | Flutter mobile application | User authentication, QR scanning, unlock request, session/cart/telemetry display, wallet/admin screens, and a separate simulated demo checkout. State is managed with Riverpod-provided `ChangeNotifier` objects. |
| `edge/raspberry_pi_legacy/` | Older/alternate Pi prototype | Separate weight-detection/session prototype with a different backend client. It is not imported by `edge/pi_gateway/`, is not selected by the systemd unit, targets an incompatible finalize URL, and is not part of the integrated runtime path. See `edge/raspberry_pi_legacy/main.py:main()` and `edge/raspberry_pi_legacy/services/backend_client.py`. |
| `deploy/systemd/`, `backend/entrypoint.sh`, `backend/Dockerfile`, `docker-compose.yml` | Deployment configuration | Backend container/systemd definitions and a Pi gateway unit. `scripts/run_pi_gateway.sh` activates the project virtual environment and starts `edge/pi_gateway/app.py`. |
| `backend/tests/`, `edge/pi_gateway/tests/` | Automated tests | Backend API/domain tests and Pi parser/detection/queue tests. |

The implementation is a modular monolith on the backend, not a collection of backend microservices. The only separate runtime programs in the main path are the Flutter app, FastAPI process, Pi gateway process, and ESP32 firmware.

## 2. Runtime architecture

| Runtime component | Where it runs | Responsibility | Communicates with |
|---|---|---|---|
| Flutter mobile application | Android/iOS/desktop target supported by Flutter; operational flow assumes a user's phone | Authenticate the user, scan cabinet QR, request unlock, poll session/cart/telemetry, show orders/wallet, and run an optional local demo | FastAPI over HTTP/REST; phone camera through `mobile_scanner`; secure local storage for tokens |
| FastAPI backend | Server/container, Uvicorn on port 8000 | API, authorization, shopping state machine, persistence, order/payment logic, ingestion of Pi events and telemetry | Mobile and Pi over HTTP; relational DB through SQLAlchemy; optional Redis through `redis-py` |
| Raspberry Pi gateway | Raspberry Pi/Linux Python process | Hardware/backend bridge, in-memory temporary cart, local detection, pending-unlock polling, outbound durable queue | ESP32 over serial UART; FastAPI over HTTP; local SQLite outbox |
| ESP32 firmware | ESP32 | HX711 sampling, moving average, text UART protocol, relay operation | Pi over UART; HX711 over clock/data GPIO; relay over GPIO |
| Relational database | SQLite by default in the backend process/container; external PostgreSQL if `DATABASE_URL` is configured accordingly | Durable backend records: users, sessions, events, telemetry, snapshots, orders, wallet ledger, cabinet inventory, idempotency records | FastAPI only |
| Pi SQLite outbox | Pi local filesystem, default `./data/pi_gateway_queue.db` | Durable pending/sent/failed outbound HTTP request records | Pi gateway only |
| Redis | Optional external process; disabled by default | Best-effort TTL cache for latest hardware, weight, temporary-cart, active mock session, and heartbeat data | FastAPI only |
| Load cell/HX711 | Cabinet shelf; current firmware enables shelf 1 only | Produce aggregate shelf weight | ESP32 GPIO driver |
| Door lock relay | Cabinet; GPIO 4 | Energize/de-energize lock | ESP32 firmware |
| Door sensor | Not implemented | No GPIO input or physical door-state source exists | None |
| Product camera | Optional Pi runtime added; hardware validation in progress | Logitech C270 frames feed the Edge Impulse runner when AI fusion is enabled | Pi USB/video device |
| AI inference service | Optional Pi runtime added; hardware validation in progress | Runs the `.eim` object-detection model, stabilizes labels, maps label to SKU, and requires a matching loadcell delta before cart mutation | Pi camera and local fusion engine |

Evidence: backend defaults are in `backend/app/core/config.py:Settings` (about lines 7-47); Docker overrides are in `docker-compose.yml` (about lines 19-40); Pi settings are in `edge/pi_gateway/config.py:Settings` (about lines 61-107); active shelf/relay definitions are in `firmware/esp32_node_1/main/esp32_node.c` (about lines 15-73) and `firmware/esp32_node_1/components/lock/lock.c:lock_init()` (about lines 9-26).

## 3. Communication matrix

| Source | Destination | Protocol | Direction | Purpose | Source files |
|---|---|---|---|---|---|
| Mobile | FastAPI | HTTP/REST JSON | Request/response | Auth, QR, unlock, polling, wallet, orders, admin, demo payment | `mobile/lib/core/network/api_client.dart:ApiClient`; `lib/core/constants/api_endpoints.dart` |
| FastAPI | Mobile | HTTP response only | Response to a mobile request | Return session, cart, telemetry, order, wallet data | `backend/app/api/v1/*.py`; no server-initiated channel |
| Pi | FastAPI | HTTP/REST JSON with device headers | Request/response | Create/poll sessions, events, telemetry, temp cart, finalize cart | `edge/pi_gateway/backend_client.py:BackendClient` (about lines 39-208) |
| Pi | ESP32 | UART 115200 8N1, newline-terminated ASCII commands | Pi to ESP32 | `UNLOCK`, `STATUS`, `TARE`, `PING` | `edge/pi_gateway/serial_bridge.py:SerialBridge.send_command()`; `firmware/esp32_node_1/components/pi_uart/pi_uart.c:init_uart()` |
| ESP32 | Pi | UART 115200 8N1, text records | ESP32 to Pi | Ready, weight, lock/status telemetry | `firmware/esp32_node_1/main/esp32_node.c:send_shelf_uart_snapshot(), read_lock_pi()`; `edge/pi_gateway/uart_parser.py:parse_uart_line()` |
| ESP32 | HX711/load cells | Bit-banged clock/data GPIO | ESP32 reads sensor | Sample shelf weight | `firmware/esp32_node_1/components/hx711/hx711.c:hx711_read_raw(), hx711_read_weight()` |
| ESP32 | Lock relay | Digital GPIO | ESP32 writes actuator | Open/close lock | `firmware/esp32_node_1/components/lock/lock.c:lock_open(), lock_close()` |
| Pi | Pi SQLite | SQLite SQL | Local read/write | Durable HTTP outbox | `edge/pi_gateway/durable_queue.py:DurableQueue` |
| FastAPI | relational DB | SQLAlchemy/DBAPI | Local/network DB calls | Durable domain persistence | `backend/app/db/session.py`; `backend/app/repositories/` |
| FastAPI | Redis | Redis commands `PING`, `GET`, `SET EX` | Request/response | Optional TTL latest-value cache | `backend/app/core/redis_client.py:RedisClient`; `backend/app/services/live_cache_service.py` |
| Mobile | phone camera | Flutter platform/plugin API | Local input | Scan registration/static/dynamic QR | `mobile/lib/features/qr/presentation/screens/qr_scanner_screen.dart` |

Protocol determination from application source:

- **UART: used.** It is the only ESP32/Pi transport.
- **HTTP/REST: used.** Both mobile and Pi call FastAPI.
- **Polling: used.** Pi polls pending unlocks every 2 seconds; the normal mobile home flow polls current session every 5 seconds, and `SessionActiveScreen` polls the temp cart every 2 seconds.
- **WebSocket: not used.** No WebSocket route/client appears in application source.
- **MQTT: not used.** There is no MQTT client, broker connection, publish, subscribe, or application topic in ESP32, Pi, backend, or mobile source. ESP-IDF configuration alone is not counted.
- **Redis Pub/Sub: not used.** Only synchronous key/value commands and `PING` are implemented.
- **SSE: not used.** No event-stream endpoint or client exists.
- **Push notifications: not used.** No FCM/APNs application flow exists.
- **In-process observer notification: used in mobile.** Flutter providers call `notifyListeners()` after HTTP results; this is local UI state propagation, not network messaging.

Polling evidence: `edge/pi_gateway/session_controller.py:SessionController._check_pending_unlock()` (about lines 140-157), `mobile/lib/features/session/presentation/providers/session_provider.dart:SessionProvider.startPolling()` (about lines 167-180), and `mobile/lib/features/session/presentation/screens/session_active_screen.dart:_startCartPolling()` (about lines 32-64).

## 4. ESP32 <-> Raspberry Pi communication

### UART transport and framing

The firmware configures UART 1 at 115200 baud, 8 data bits, no parity, one stop bit, and no flow control, on TX GPIO 17/RX GPIO 16. See `firmware/esp32_node_1/components/pi_uart/include/pi_uart.h` (about lines 8-12) and `firmware/esp32_node_1/components/pi_uart/pi_uart.c:init_uart()` (about lines 7-25).

The Pi sends ASCII commands with a trailing newline in `edge/pi_gateway/serial_bridge.py:SerialBridge.send_command()` (about lines 80-100). ESP32 responses and telemetry also end in `\n`. The Pi buffers bytes until newline in `SerialBridge.read_line()` (about lines 102-136), then calls `edge/pi_gateway/uart_parser.py:parse_uart_line()`.

The ESP32 receive side is less strictly framed: `firmware/esp32_node_1/main/esp32_node.c:read_lock_pi()` (about lines 212-246) reads an arbitrary chunk, NUL-terminates it, and tests it with `strstr()`. It does not assemble partial lines or iterate multiple framed commands. Its precedence is `UNLOCK`, then `STATUS`, `TARE`, and `PING`.

### Pi to ESP32 messages

| Command | Firmware behavior | Response emitted |
|---|---|---|
| `UNLOCK\n` | Calls `lock_open()`, waits 5 seconds, then calls `lock_close()` | `LOCK: unlocked`, then `LOCK: locked` |
| `STATUS\n` | Formats current shelf 1 weight | `STATUS: door=closed;lock=locked;weight=<value>`; door and lock strings are hardcoded |
| `TARE\n` | Runs shelf 1 tare using 20 samples | `TARE: SHELF_1 OK` even when tare obtains no valid sample |
| `PING\n` | Connectivity probe | `READY: ESP32_SMART_VENDING` |

Implementation: `firmware/esp32_node_1/main/esp32_node.c:read_lock_pi()` (about lines 218-245), `tare_shelf()` (about lines 111-139), and `edge/pi_gateway/session_controller.py` calls to `SerialBridge.send_command()` (about lines 103, 178, and 511).

### ESP32 to Pi messages

Current firmware actually emits:

- `READY: ESP32_SMART_VENDING` at boot and on `PING`.
- `SHELF_1: TOTAL=<grams>` every 500 ms. The enabled shelf is an eight-sample moving average.
- `LOCK: unlocked` and `LOCK: locked` around the fixed five-second unlock period.
- `STATUS: door=closed;lock=locked;weight=<grams>` on request.
- `TARE: SHELF_1 OK` after tare.

Sources: `firmware/esp32_node_1/main/esp32_node.c:send_shelf_uart_snapshot()` (about lines 176-182), `shelf_uart_task()` (about lines 184-205), and `read_lock_pi()` (about lines 212-246).

`edge/pi_gateway/uart_parser.py:parse_uart_line()` (about lines 12-103) additionally recognizes legacy/general forms: `WEIGHT:<n>`, `LOCKED`, `UNLOCKED`, `LOCK: opened|failed|locked|unlocked`, `DOOR: open|closed`, `LOCK_TAG: OPEN DOOR|CLOSE DOOR`, `RELAY: ...`, `ERROR:<text>`, and semicolon-separated `STATUS`. Those extra forms are parser capabilities, not messages emitted by the current firmware. The current `TARE:` response is not recognized by the Pi parser and is logged as unsupported.

### Telemetry, door events, and errors

Weight telemetry is continuous; it is not a discrete pickup message. Product pickup/return decisions occur on the Pi after parsing a weight value.

There is no door sensor in firmware. Current ESP32 never emits `DOOR:`. On unlock, the Pi synthesizes `door_opened` immediately after successfully writing the `UNLOCK` command. When firmware emits `LOCK: locked` five seconds later, `SessionController._handle_lock()` treats it as a fallback door-close event. See `edge/pi_gateway/session_controller.py:_start_dynamic_session()` (about lines 103-121), `_start_static_session()` (about lines 175-195), and `_handle_lock()` (about lines 376-393).

HX711 timeouts are logged on ESP32 and the sample is skipped; they are not sent to the Pi (`firmware/esp32_node_1/components/hx711/hx711.c:hx711_read_raw()` and `firmware/esp32_node_1/main/esp32_node.c:read_shelf_weight()`, about lines 141-155). Unknown UART commands receive no response. The Pi logs malformed/unsupported lines and continues. Serial connect/write/read failures are caught in `edge/pi_gateway/serial_bridge.py`; the controller publishes online/offline/error-related backend events where its control path handles them.

## 5. Raspberry Pi <-> Backend communication

All integrated Pi calls are implemented by `edge/pi_gateway/backend_client.py:BackendClient`:

| Method and path | Body/query | Handling |
|---|---|---|
| `POST /api/v1/sessions/from-qr` | `{token, cabinet_code}` | Synchronous; returns a session used to initialize local Pi state |
| `GET /api/v1/device/pending-unlock` | `cabinet_code` query | Synchronous; 404 means no request; polled every 2 s |
| `GET /api/v1/cabinets?offset=0&limit=100` | Query only | Fallback cabinet-ID resolution; unlike device-write routes, this backend route is unauthenticated |
| `POST /api/v1/device-events` | `cabinet_id`, optional `session_id`, `device_type="raspberry_pi"`, `device_code`, `event_type`, `correlation_id`, `payload_json` | Enqueued before immediate send |
| `POST /api/v1/device-telemetry/hardware-status` | Device/session time, online/door/lock/relay state, current/stable/baseline weight, stability and queue sync counters | Enqueued before immediate send |
| `POST /api/v1/device-telemetry/weight` | Device/session time, current/stable/baseline weight, stability | Enqueued before immediate send |
| `POST /api/v1/device-telemetry/temp-cart` | `session_id`, `snapshot_version`, `items`, `total_quantity` | Enqueued before immediate send |
| `POST /api/v1/sessions/{session_id}/finalize-cart` | `items`, `confidence`, `source`, `note` | Enqueued with stable key `finalize-{session_id}` |

Model-to-body conversion is in `edge/pi_gateway/models.py:HardwareStatus.to_payload(), WeightTelemetry.to_payload(), TempCart.to_temp_cart_payload()` (about lines 82-106). `BackendClient.send_sync_result()` also contains a dormant call to `POST /device-telemetry/sync-result`; it is never called and the backend has no corresponding route, so it is not part of current traffic.

`BackendClient._request()` (about lines 309-364) uses `httpx.Client`, default timeout 8 seconds, and two retries after the first attempt for transport-level `httpx.RequestError`, with a fixed 1.5-second delay. HTTP 4xx/5xx responses are not retried by this synchronous helper. Values are configurable in `edge/pi_gateway/config.py:Settings`.

Queued requests are inserted into SQLite before the first HTTP attempt by `_queue_request()` (about lines 217-257). `_send_queue_item()` treats any 2xx response as acknowledged; a transport exception or any non-2xx response returns the row to pending unless the optional attempt limit has been reached. The default has no maximum attempt count. Device calls include `X-Device-Code` and `X-Device-Key`; queued work also carries `X-Event-ID`, `X-Correlation-ID`, and/or `Idempotency-Key` where applicable (`BackendClient._device_headers()` about lines 366-372).

Event correlation IDs created by the controller use `event_type:session-or-cabinet:epoch-ms` (`edge/pi_gateway/session_controller.py:_send_device_event()`, about lines 537-548). Queue event IDs are UUIDs. Finalization uses a stable per-session idempotency key.

### Hardware-event flow to backend

1. `SessionController.poll_once()` reads one UART record and parses it (`edge/pi_gateway/session_controller.py`, about lines 204-270).
2. A weight record reaches `_handle_weight()`, which updates direct or stable detection and possibly mutates the Pi `TempCart` (`about lines 272-354, 409-443`).
3. The controller asks `TelemetryService` to send current weight/cart state. That service rate-limits and fingerprints the data (`edge/pi_gateway/telemetry_service.py:publish()`, about lines 29-96).
4. `BackendClient` writes the request to the SQLite outbox and attempts HTTP delivery.
5. FastAPI validates device credentials, inserts raw telemetry/cart snapshots, updates process-local latest state, and optionally writes Redis. Product event semantics are encoded in cart snapshots; the Pi does not post a separate `product_taken` or `product_returned` device-event type.

## 6. Offline / durable queue

`edge/pi_gateway/durable_queue.py:DurableQueue` implements a SQLite outbox table named `outbox_queue` (schema around lines 243-278).

Each row stores a unique `event_id`, optional correlation/idempotency keys, monotonically assigned `sequence_no`, session/device/cabinet IDs, endpoint/method, JSON headers/body, state, attempt counters, next-attempt time, timestamps, last error, and eventual acknowledgement status/body.

- **When stored:** every event, telemetry, cart, and finalize request is inserted and committed before its first HTTP attempt (`BackendClient._queue_request()`, about lines 217-257).
- **Retry:** startup calls `sync_pending_queue()`, and every controller iteration calls it again. Due rows are ordered by `sequence_no, id`; failures are scheduled after the configured fixed queue retry delay, default 5 seconds. Default `queue_max_attempts=None` means indefinite attempts.
- **Removal:** records are never deleted. Successful rows are changed to `sent` and retain their acknowledgement; terminal failures also remain.
- **Duplicate protection:** `event_id` is database-unique. Before enqueuing, the client reuses a matching pending or sent idempotency key. The `idempotency_key` column itself is indexed but not unique, so this is application-level protection rather than a concurrency-proof database constraint.
- **Ordering:** attempts begin in sequence order, but replay continues to later rows if an earlier row fails. It therefore does not guarantee strict causal delivery order.
- **After reconnection:** once a row's `next_attempt_at` is due, normal polling replays it and marks it `sent` on 2xx. A lost HTTP response can cause the same body to be submitted again.

Backend idempotency covers device events and finalize-cart through `backend/app/services/idempotency_service.py:begin_idempotent_request()` and the relevant handlers/services. Telemetry endpoints do not use that service, despite receiving Pi idempotency headers. Consequently, response loss can create duplicate raw telemetry and cart-snapshot rows.

## 7. Backend API architecture

All paths below are prefixed by `/api/v1`. Important routes are grouped by domain.

### Authentication and user

- `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`: `backend/app/api/v1/auth.py`; `AuthService`; `users` and `refresh_tokens`.
- `GET /users/me`, `PATCH /users/me`: `backend/app/api/v1/users.py`; `UserService`; `users`.

### Vending machine/device and admin

- `POST /cabinets`, `GET /cabinets`, `GET /cabinets/{cabinet_id}`, `POST /cabinets/{cabinet_id}/device-credentials/rotate`: `backend/app/api/v1/cabinets.py`; `CabinetService`; `cabinets`.
- `GET /device/pending-unlock`: `backend/app/api/v1/device.py:get_pending_unlock()` (about lines 14-51); `ShoppingSessionRepository`; reads `shopping_sessions` and `cabinets`.
- `POST /admin/cabinets/{cabinet_id}/inventory`, `GET .../inventory`, `POST .../refill`, `GET .../refill-logs`: `backend/app/api/v1/admin_inventory.py`; `AdminInventoryService`; `cabinet_inventory`, `cabinet_refill_logs`, `cabinet_refill_items`, and cabinet/session reads.

### Shopping session and cart-related routes

| Method/path | Handler | Service | Entities affected/read |
|---|---|---|---|
| `POST /sessions/from-qr` | `create_session_from_qr` | `ShoppingSessionService.create_from_dynamic_qr()` | reads QR token/cabinet/user; inserts `shopping_sessions`; links `qr_access_tokens` |
| `POST /sessions/request-unlock` | `request_unlock` | `ShoppingSessionService.request_unlock()` | reads cabinet/user; inserts an `AUTHORIZED` `shopping_session` |
| `POST /sessions/open` | `open_session` | `ShoppingSessionService.open_mock_session()` | inserts an `ACTIVE` mock `shopping_session`; optional Redis active-session key |
| `GET /sessions` | `list_sessions` | `ShoppingSessionService.list_sessions()` | reads `shopping_sessions` |
| `GET /sessions/me/current` | `get_my_current_session` | `ShoppingSessionService.get_current_for_user()` | reads current user's session |
| `GET /sessions/{session_id}` | `get_session` | `ShoppingSessionService.get_session()` | reads session |
| `POST /sessions/{session_id}/finalize-cart` | `finalize_cart` | `ShoppingSessionService.finalize_cart()` then `OrderService.create_from_session()` | validates `device_events`; inserts `session_cart_snapshots`, `orders`, `order_items`, `idempotency_keys`; updates session total but leaves it pending unless auto-pay is enabled |
| `POST /device-events` | `create_device_event` | `DeviceEventService.process_event()` | inserts `device_events`; transitions `shopping_sessions`; uses `idempotency_keys` |
| `POST /device-telemetry/temp-cart` | `create_temp_cart_telemetry` | snapshot repository plus live cache | inserts `session_cart_snapshots`; overwrites in-process temp cart; optional Redis write |
| `GET /device-telemetry/sessions/{session_id}/temp-cart` | `get_latest_temp_cart_for_session` | `TempCartTelemetryStore.get()` | reads process-local memory only |

Session routes are in `backend/app/api/v1/shopping_sessions.py` (handlers around lines 31, 64, 101, 153, 173, 185, 200, and 258). Device-event ingestion is in `backend/app/api/v1/device_events.py:create_device_event()` (about lines 19-64). Telemetry cart routes are in `backend/app/api/v1/device_telemetry.py` (about lines 108-152 and 253-267).

### Products

There is no product domain route, product service, or product model. Cabinet inventory is keyed by free-form `product_sku` and stores a snapshot of name, price, weight, and quantity. The Pi has an unrelated static Python catalog.

### Telemetry and hardware events

- `POST /device-telemetry/hardware-status`, `POST /device-telemetry/weight`, `POST /device-telemetry/temp-cart`: authenticated device ingestion; `backend/app/api/v1/device_telemetry.py`; `device_telemetry_raw`, `session_cart_snapshots`, process memory, optional Redis.
- `GET /device-telemetry/cabinets/{cabinet_id}/latest`, `GET /device-telemetry/sessions/{session_id}/latest`, `GET /device-telemetry/sessions/{session_id}/temp-cart`: latest-value reads.
- `POST /device-events`, `GET /device-events`, `GET /device-events/{event_id}`: `backend/app/api/v1/device_events.py`; `DeviceEventService`; `device_events`, session transitions, and idempotency records.

### Payment, order, and wallet

- `GET /orders/me`, `GET /orders/{order_id}`, `GET /orders/by-session/{session_id}`: `backend/app/api/v1/orders.py`; `OrderService`; reads `orders`/`order_items`.
- `POST /orders/{order_id}/pay`: `backend/app/api/v1/payments.py:pay_order()` (about lines 19-73); `PaymentService.pay_order()`; updates `wallets`, `orders`, `shopping_sessions`, inserts `wallet_transactions`.
- `POST /orders/{order_id}/refund`: `backend/app/api/v1/payments.py:refund_order()`; `PaymentService.refund_order()`; updates wallet/order and inserts a wallet transaction.
- `GET /wallets/me`, `POST /wallets/me`, `POST /wallets/me/topup`, `GET /wallets/me/transactions`: `backend/app/api/v1/wallets.py`; `WalletService`; `wallets`, `wallet_transactions`.

## 8. Shopping session state machine

The implemented enum is `ACTIVE`, `CREATED`, `AUTHORIZED`, `UNLOCKED`, `SHOPPING`, `PENDING_CHECKOUT`, `COMPLETED`, `CANCELLED`, and `FAILED` in `backend/app/models/shopping_session.py:ShoppingSessionStatus` (about lines 12-21). Names such as `IDLE`, `UNLOCKING`, `DOOR_OPEN`, `DOOR_CLOSED`, `CHECKOUT`, and `PAYMENT` are not stored states and are not added here.

| From | Trigger/code | To |
|---|---|---|
| none | Static mobile unlock request or dynamic QR creation in `ShoppingSessionService.request_unlock()/create_from_dynamic_qr()` | `AUTHORIZED` |
| none | Mock `POST /sessions/open`, `ShoppingSessionService.open_mock_session()` | `ACTIVE` |
| `AUTHORIZED` | `UNLOCK_SENT` device event, `DeviceEventService.process_event()` | `SHOPPING` and `opened_at` set |
| `AUTHORIZED` or `UNLOCKED` | `DOOR_OPENED` event | `SHOPPING` and `opened_at` set |
| `AUTHORIZED` | `UNLOCK_FAILED` event | `FAILED` |
| `SHOPPING` or `UNLOCKED` | `DOOR_CLOSED` event | `PENDING_CHECKOUT` and `closed_at` set |
| `PENDING_CHECKOUT` | Same `DOOR_CLOSED` event with `payload_json.empty_cart=true` | immediately `COMPLETED` |
| `PENDING_CHECKOUT` | `CART_READY` event | remains `PENDING_CHECKOUT`; event is only a finalize prerequisite |
| `PENDING_CHECKOUT` | `finalize_cart()` with nonempty items and a persisted `CART_READY` event | remains `PENDING_CHECKOUT`; order becomes `CONFIRMED`/`UNPAID` |
| `PENDING_CHECKOUT` | `PaymentService.pay_order()` succeeds | `COMPLETED`; order becomes `COMPLETED`/`PAID` |

Transition rules are defined in `backend/app/services/state_machine.py:SHOPPING_SESSION_TRANSITIONS` (about lines 47-79) and applied by `transition_shopping_session()` (about lines 158-165). Event-driven transitions are in `backend/app/services/device_event_service.py:process_event()` (about lines 110-157). Finalization is in `backend/app/services/shopping_session_service.py:finalize_cart()` (about lines 202-229); payment completion is in `backend/app/services/payment_service.py:pay_order()` (about lines 56-86).

Implementation facts:

- `UNLOCKED` is allowed in the transition table but no current code writes that state.
- Production/static and dynamic sessions start directly as `AUTHORIZED`; current code does not instantiate `CREATED` for these paths.
- `ACTIVE` is created only by the mock-open route but is absent from `SHOPPING_SESSION_TRANSITIONS`, so device event transitions are not defined for it.
- `CANCELLED` appears in the enum/allowed map, but no current API/service invokes a session cancellation transition.
- Payment has order/payment-status transitions, but there is no separate session `PAYMENT` state.

## 9. Product detection flow

The actual integrated pipeline is:

```text
load-cell bridge -> HX711 -> ESP32 moving average -> UART weight text
-> Pi weight decision -> Pi in-memory TempCart -> queued HTTP temp-cart snapshot
-> backend DB snapshot + process-local latest state (+ optional Redis cache)
-> mobile polling -> provider state -> UI
```

The optional Pi AI path is implemented in `edge/pi_gateway/vision_runner.py` and `edge/pi_gateway/ai_weight_fusion.py`. It is disabled by default and requires the Edge Impulse Python SDK, a local `.eim` file, and `AI_FUSION_ENABLED=true`. ROI-to-slot filtering and full physical end-to-end validation remain incomplete.

### Sensor and ESP32 processing

Current firmware configures three shelf slots but enables only shelf 1. Shelf 1 reads one HX711 channel representing its load-cell bridge, performs an eight-sample moving average, and emits the total every 500 ms. See `firmware/esp32_node_1/main/esp32_node.c` constants/configuration (about lines 15-73), `read_shelf_weight()` (about lines 141-155), `update_shelf_moving_average()` (about lines 157-174), and `shelf_uart_task()` (about lines 184-205).

### Pi decisions

The default `direct_loadcell_cart_enabled=True` path is `edge/pi_gateway/session_controller.py:_handle_direct_loadcell_cart()` (about lines 292-354):

- It considers only the first entry in `edge/pi_gateway/product_catalog.py:PRODUCT_CATALOG`: `milo`, configured at 110 g with ±10 g tolerance.
- Absolute shelf weight in the product range means “product present”; weight at or below the 30 g empty threshold means “shelf empty.”
- During an active session, a transition from remembered-present to empty adds one catalog item if it is not already in the cart. A transition back to product-present removes it if it is in the cart.
- That state latch/cart-quantity check prevents repeated mutations while the same condition persists. This direct branch does not use the stable-window spread or cooldown settings.

If the absolute reading is neither product-present nor empty, control falls through to `StableWeightEngine.observe()` in `edge/pi_gateway/weight_detection.py` (about lines 47-171):

- Eight readings must have a spread no greater than 6 g.
- A reference delta smaller than 45 g or larger than 3000 g is ignored.
- Negative delta is matched as pickup against catalog unit weight × quantity 1..3.
- Positive delta is matched as return only against SKUs currently in the cart.
- A best residual within half the product tolerance is high confidence; within full tolerance is low confidence; otherwise it is uncertain.
- The default cooldown is 1.5 s. Both high- and low-confidence matches mutate the cart in `SessionController._apply_weight_detection()` (about lines 409-443); uncertain detections do not.

There is no learned confidence score. Backend finalization receives a configured constant default confidence of 0.90 plus a note containing the uncertain-detection count (`SessionController._finalize_session()`, about lines 445-500).

There are no `product_taken`/`product_returned` API events. Detection is represented by changed cart snapshots. The Pi catalog now contains Milo, TH Milk, Ovaltine, Vinamilk Chocolate, and Vinamilk Less Sugar. The direct single-shelf path still uses only the first catalog item (Milo); the stable-weight fallback can search all five products.

## 10. Shopping cart architecture

The current system has several cart representations with different roles:

| Location | Role | Durability/authority |
|---|---|---|
| Pi `TempCart` | Working cart during a physical session; this is where pickup/return mutates quantity | In memory only; operational source for finalization |
| Backend `TempCartTelemetryStore` | Latest cart returned to mobile polling | Process memory only; last received payload wins |
| Redis temp-cart key | Optional cached latest cart | TTL cache; written but not read by the mobile temp-cart endpoint |
| `session_cart_snapshots` | Append-only telemetry/final cart snapshots | Durable relational history; not read to reconstruct the live cart endpoint |
| `orders` and `order_items` | Final purchased cart | Durable authoritative purchase record after finalize |

Pi cart operations are in `edge/pi_gateway/temp_cart.py:TempCart` (about lines 12-105). Backend telemetry ingestion inserts a `SessionCartSnapshot`, then updates process memory and optional Redis in `backend/app/api/v1/device_telemetry.py:create_temp_cart_telemetry()` (about lines 108-152). `GET .../temp-cart` reads only `backend/app/services/temp_cart_telemetry_store.py:TempCartTelemetryStore` (about lines 32-65).

Finalization inserts another final snapshot and creates `Order`/`OrderItem` records in `ShoppingSessionService.finalize_cart()` and `OrderService.create_from_session()` (`backend/app/services/order_service.py`, about lines 55-99). The backend trusts item SKU/name/price/weight/product ID supplied by the Pi; it does not reconcile the final cart with cabinet inventory and does not decrement `cabinet_inventory` during purchase.

Duplicate controls differ by write:

- Finalize-cart has a stable Pi idempotency key and backend response caching.
- Device events use both request idempotency and an application correlation-ID lookup.
- Temporary-cart telemetry does not apply backend idempotency; every accepted retry appends a snapshot, and the in-memory store has no snapshot-version ordering check.

## 11. Backend -> Mobile App update mechanism

The mobile application learns about physical pickup/return by **HTTP polling**, not by a real-time channel.

Full implemented path:

1. ESP32 emits `SHELF_1: TOTAL=...` (`firmware/esp32_node_1/main/esp32_node.c:send_shelf_uart_snapshot()`).
2. Pi parses it and changes `TempCart` if weight rules match (`edge/pi_gateway/session_controller.py:_handle_weight(), _handle_direct_loadcell_cart(), _apply_weight_detection()`).
3. Pi queues and POSTs `/api/v1/device-telemetry/temp-cart` through `TelemetryService.publish()` and `BackendClient.send_temp_cart()`.
4. Backend commits a `session_cart_snapshots` row, overwrites `TempCartTelemetryStore`, and optionally caches the same payload in Redis (`backend/app/api/v1/device_telemetry.py:create_temp_cart_telemetry()`).
5. Mobile's `SessionProvider.loadCurrentSession()` calls `refreshLiveData()`, which GETs `/device-telemetry/sessions/{id}/temp-cart` and `/latest`, then stores `_liveTempCart` and calls `notifyListeners()` (`mobile/lib/features/session/presentation/providers/session_provider.dart`, about lines 59-105).
6. The home flow repeats this every five seconds via `SessionProvider.startPolling()` (about lines 167-180). `SessionActiveScreen` has a separate two-second cart poll (about lines 32-64).
7. Widgets rebuild from provider state. The home active-session body reads `provider.liveTempCart` in `home_screen.dart` (about lines 748-758); `SessionActiveScreen` reads it in its polling callback (about lines 60-87).

There is no WebSocket, SSE, Redis Pub/Sub, push notification, or backend-initiated mobile channel. Redis is not involved in fan-out. If no mobile poll occurs, the UI does not learn about the update. The separate demo provider mutates its own local `_cart` from button taps and does not represent hardware-originated updates (`mobile/lib/features/demo/presentation/providers/demo_provider.dart`, about lines 141-187).

## 12. Mobile application

The Flutter app uses:

- `ApiClient`/Dio for JSON REST, bearer access tokens, secure refresh-token storage, one refresh attempt on HTTP 401, and one replay of the original request (`mobile/lib/core/network/api_client.dart`, about lines 10-17, 44-100, 168-221).
- Repository classes for auth, session, wallet, order, QR, registration, admin inventory, and demo API calls under `mobile/lib/features/*/data/`.
- Riverpod providers that expose `ChangeNotifier` state in `mobile/lib/app/providers.dart`.
- `SessionProvider` for current session, latest telemetry/temp cart, unlock request, and polling.
- `QrScannerScreen` and `mobile_scanner` for QR input; scan routing is in `qr_scanner_screen.dart` (about lines 51-70).
- `HomeScreen._bootstrap()` to load state and start five-second polling (`home_screen.dart`, about lines 42-53).

Endpoints used by normal app code include:

- Auth: `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/me`.
- Wallet: `/wallets/me`, `/wallets/me/topup`, `/wallets/me/transactions`.
- QR/registration: `/qr-access/generate`, `/qr-access/me`, `/qr-access/validate`, `/registration/validate`.
- Sessions: `/sessions/request-unlock`, `/sessions/me/current`, `/sessions/{id}`, plus repository support for `/sessions` and `/sessions/open`.
- Live data: `/device-telemetry/sessions/{id}/latest`, `/device-telemetry/sessions/{id}/temp-cart`.
- Orders: `/orders/me`, `/orders/{id}`, `/orders/by-session/{id}`.
- Admin: cabinet inventory/refill/refill logs.

The demo feature additionally calls `/sessions/from-qr`, `/device-events`, `/sessions/{id}/finalize-cart`, `/orders/{id}/pay`, and `/orders/{id}/refund`, and sends only the shared `X-Device-Key` in `demo_backend_repository.dart` (about lines 185-193). The normal physical-session UI has no automatic pay call. Backend `AUTO_PAY_ON_FINALIZE` defaults to false (`backend/app/core/config.py:Settings`), so a normal physical finalize creates an unpaid order unless deployment configuration enables auto-pay or another caller invokes the pay endpoint.

## 13. Redis

Redis exists only as an optional best-effort live-value cache.

`backend/app/core/redis_client.py:RedisClient` (about lines 21-75) implements connect/ping, `SET` with TTL, `GET`, and close. `backend/app/services/live_cache_service.py` (about lines 10-75) defines keys for latest hardware status, latest weight, latest temp cart, active mock session, and heartbeat. Redis is disabled by default; `docker-compose.yml` exposes it only through an optional profile.

Redis is **not** used for:

- Pub/Sub;
- a queue;
- distributed locks;
- WebSocket/SSE fan-out;
- the authoritative shopping session or cart;
- payment/order durability.

Telemetry writes first persist relational records/update local memory and then make a best-effort Redis write. Redis failures return false/none and do not roll back the main operation. The live temp-cart GET route does not read Redis. `open_mock_session()` writes an active-session cache entry, but relational `shopping_sessions` remains the durable session store.

## 14. Database

The backend uses one SQLAlchemy relational database configured by `DATABASE_URL` (`backend/app/db/session.py`, about lines 19-37). The default is SQLite at `sqlite:///./smart_vending_demo.db`; PostgreSQL is supported by installed driver/configuration if an external PostgreSQL URL is supplied. No PostgreSQL service is defined in `docker-compose.yml`. Separately, Pi uses its own SQLite outbox.

Important backend tables/models:

- `users`, `refresh_tokens`: identity and refresh-token lifecycle.
- `cabinets`, `registration_qr_tokens`: device identity and registration.
- `cabinet_inventory`, `cabinet_refill_logs`, `cabinet_refill_items`: admin inventory/refill ledger. `(cabinet_id, product_sku)` is unique.
- `qr_access_tokens`: user/cabinet access token, linked one-to-one to a shopping session after use.
- `shopping_sessions`: user/cabinet/state/timestamps/total; relates to events, snapshots, and at most one order.
- `device_events`: hardware lifecycle/event audit with correlation ID.
- `device_telemetry_raw`: append-only raw hardware/weight JSON; cabinet/session identifiers are audit fields rather than enforced foreign keys.
- `session_cart_snapshots`: append-only JSON cart snapshots by source/version.
- `orders`, `order_items`: final cart and purchase status; session is unique per order.
- `wallets`, `wallet_transactions`: cached wallet balance plus immutable transaction ledger references to orders.
- `idempotency_keys`: unique request key, method/path/hash, cached response/status.

Model evidence: `backend/app/models/shopping_session.py`, `device_event.py`, `device_telemetry_raw.py`, `session_cart_snapshot.py`, `order.py`, `order_item.py`, `wallet.py`, `wallet_transaction.py`, `cabinet_inventory.py`, and `idempotency_key.py`.

There is no `products` table and no mutable `cart`/`cart_items` table. The cart becomes durable purchase state only as snapshots and then `order_items`.

## 15. Authentication and authorization

### Mobile to backend

Normal protected mobile calls use `Authorization: Bearer <JWT>`. `backend/app/api/deps.py:get_current_user()` (about lines 21-53) verifies the access JWT, loads the user, and requires an active account. Admin/operator dependencies add role checks (about lines 59-80). Access JWT signing/verification is in `backend/app/core/security.py` (about lines 50-113); opaque refresh-token hashes are stored in `refresh_tokens` through `AuthService`.

The Flutter `ApiClient` injects the access token and refreshes it on 401. Not every backend read route is protected: current cabinet create/list/get/rotate routes, session list/get-by-ID, device-event reads, and several latest telemetry reads have no user dependency in their route signature. This is the implemented authorization boundary, not an inferred policy.

### Pi to backend

Device-write endpoints depend on `get_current_device_cabinet()` in `backend/app/api/deps.py` (about lines 102-128). The integrated Pi sends `X-Device-Code` and `X-Device-Key`; backend looks up that cabinet and verifies the stored PBKDF2 device-key hash. If no device code is supplied, backend can validate the shared `PI_SHARED_API_KEY` and returns no cabinet binding. Route/service code then performs cabinet matching where implemented.

Pi has no bearer user token. Dynamic QR session creation derives the user from the QR token; static unlock sessions are created by the authenticated mobile request and then discovered by the Pi.

### Device/ESP32 to backend

ESP32 never connects to FastAPI and has no network credential. Its UART channel to Pi is unauthenticated. Pi acts as the authenticated backend device principal.

## 16. Purchase sequence

### A. User opens the vending machine

1. Mobile scans a static cabinet QR with `QrScannerScreen`; the result invokes `SessionProvider.requestUnlock()` (`session_provider.dart`, about lines 208-250).
2. `SessionRepository.requestUnlock()` POSTs `/sessions/request-unlock` (`session_repository.dart`, about lines 22-30). Backend creates an `AUTHORIZED` session.
3. Pi's `_check_pending_unlock()` polls `/device/pending-unlock` every 2 s, receives that session, resets its in-memory cart/weight detector, and writes `UNLOCK\n` to UART (`session_controller.py`, about lines 140-202).
4. Pi queues `UNLOCK_SENT` and synthesizes `DOOR_OPENED`; backend moves the session to `SHOPPING`.
5. ESP32 opens the relay, waits five seconds, closes it, and emits lock status. There is no physical confirmation that the user opened the door.

Dynamic QR starts through Pi `POST /sessions/from-qr` instead, but proceeds through the same local unlock/event code (`SessionController._start_dynamic_session()`, about lines 77-126).

### B. User removes one Milo

The static Pi catalog contains `milo` and the other four current products. In the direct single-shelf path, a present-to-empty transition is recorded as Milo because that branch uses the first catalog entry. The stable-weight fallback compares a measured delta with all catalog entries. Milo/TH Milk and Ovaltine/the two Vinamilk products have very similar gross weights, so weight alone cannot reliably distinguish those cartons without separate shelf/load-cell channels or camera classification. Relevant code: `edge/pi_gateway/product_catalog.py` and `SessionController._handle_direct_loadcell_cart()/_apply_weight_detection()`.

For a recognized catalog pickup, Pi adds the item to `TempCart`, queues the temp-cart POST, and backend exposes that snapshot for later mobile polling as described in sections 9-11.

### C. User returns the Milo

The stable fallback attempts positive-delta matching only against items already in the Pi cart (`edge/pi_gateway/weight_detection.py:StableWeightEngine._match_delta()`, about lines 129-171). If Milo is in the cart and the returned weight matches, Pi decrements/removes it and sends a new snapshot. In direct mode, return is the empty-to-product-present state transition.

### D. User closes the door

There is no door sensor. Five seconds after `UNLOCK`, firmware closes the relay and emits `LOCK: locked`. Pi treats this as door closure, queues `DOOR_CLOSED`, and schedules finalization after the default two-second delay (`SessionController._handle_lock(), _maybe_finalize()`, about lines 376-500).

### E. Backend calculates the final cart

Backend does not recalculate products from sensor data. Pi supplies the final cart. If the Pi cart is empty, it sends `DOOR_CLOSED` with `empty_cart=true`; backend immediately completes the session and Pi does not call finalize. If nonempty, Pi queues `CART_READY`, then `/sessions/{id}/finalize-cart`. Backend validates state/event prerequisites, stores the supplied snapshot, sums supplied line prices in `OrderService.create_from_session()`, and creates `orders`/`order_items` (`shopping_session_service.py:finalize_cart()`, `order_service.py:create_from_session()`).

### F. Payment is performed

Physical flow payment is conditional, not automatic by default. If `AUTO_PAY_ON_FINALIZE=true`, finalize invokes `PaymentService.pay_order()`. Otherwise an authenticated caller must POST `/orders/{order_id}/pay`; the normal session UI does not currently do so. Successful payment locks/updates the wallet balance, inserts a wallet transaction, changes order to `PAID`/`COMPLETED`, and moves the session to `COMPLETED`. Insufficient balance records a failed wallet transaction/payment result and leaves the shopping session pending (`backend/app/services/payment_service.py:pay_order()`, about lines 56-86).

The Flutter demo does explicitly call finalize then pay, but it is a local simulated-cart path rather than the hardware Milo path.

## 17. Failure scenarios

| Scenario | Current behavior |
|---|---|
| Pi loses internet | Events/telemetry/finalize bodies remain in local SQLite and are retried indefinitely by default. Detection and UART continue. The controller often treats “queued” as enough to advance local flow, so local state can progress without backend acknowledgement. |
| Backend unavailable | Same outbox behavior. Synchronous QR creation/pending-unlock requests retry transport errors only, then fail for that poll/command. Non-2xx queued responses are retried after the queue delay, including permanent 4xx responses. |
| Duplicate event | Queue event UUID prevents duplicate local `event_id`; event/finalize backend idempotency can return a cached response. Device event service also checks correlation ID, but correlation ID is not DB-unique, so concurrent races are not excluded. Telemetry/temp-cart retries can create duplicate durable rows. |
| Pi restarts | SQLite outbox survives and replays. Active session, temp cart, detection reference, and finalize timers are in memory and are lost. Pending-unlock polling recovers only sessions still in `AUTHORIZED`; it does not reconstruct already-`SHOPPING` or `PENDING_CHECKOUT` state/cart from backend snapshots. |
| ESP32 disconnects | Serial bridge reconnect attempts occur on subsequent operations. Controller marks hardware offline after no UART activity for twice the heartbeat interval and queues an offline event/status; it sends periodic `PING`. There is no session rollback or automatic cart reconstruction. |
| App disconnects | Backend/Pi flow continues. No pushed updates are buffered for the app; the app simply stops polling. |
| App reconnects | Home bootstrap loads `/sessions/me/current`, restarts five-second polling, and refreshes latest telemetry/temp cart. It can recover the current relational session, but live temp cart is unavailable if backend process memory no longer holds it. |
| Backend restarts | Relational state persists. Process-local `TempCartTelemetryStore` is cleared. Although snapshots and optional Redis may persist, the temp-cart GET endpoint does not reconstruct/read from either. Pi outbox will retry unacknowledged requests. |
| Redis unavailable | Redis client/cache operations fail best-effort; relational writes and process-local temp-cart state continue. Cache-only data is unavailable. There is no Redis-backed queue or Pub/Sub channel to interrupt. |

Sources: `edge/pi_gateway/durable_queue.py`, `backend_client.py`, `session_controller.py`; `backend/app/services/idempotency_service.py`, `device_event_service.py`, `temp_cart_telemetry_store.py`, `live_cache_service.py`; and `mobile/.../session_provider.dart`.

## 18. Architecture diagram

### Current component diagram

```mermaid
flowchart LR
    User[User] -->|scan QR / view UI| App[Flutter mobile app]
    App -->|HTTP REST + Bearer JWT\n5 s / 2 s polling| API[FastAPI modular monolith]

    API -->|SQLAlchemy| DB[(SQLite default\nor external PostgreSQL)]
    API -.->|optional GET / SET EX / PING| Redis[(Redis TTL cache)]

    Pi[Raspberry Pi gateway\nPython] -->|HTTP REST\nX-Device-Code + X-Device-Key| API
    Pi -->|SQLite SQL| Outbox[(Pi SQLite outbox)]
    Pi <-->|UART 115200 8N1\nnewline text| ESP[ESP32 firmware]
    Camera[Logitech C270] -->|USB frames| Vision[Edge Impulse vision runner]
    Vision -->|stable label + confidence| Pi
    ESP -->|HX711 clock/data GPIO| Load[Load-cell bridge]
    ESP -->|GPIO 4| Lock[Lock relay]

    QR[Phone camera] -->|mobile_scanner QR only| App

    NoDoor[No door sensor]:::missing
    NoROI[No runtime ROI-to-slot mapping]:::missing
    NoRealtime[No MQTT / WebSocket / SSE / PubSub]:::missing
    classDef missing fill:#fff1f1,stroke:#bb4444,stroke-dasharray: 5 5;
```

### Recognized product removal to mobile UI

```mermaid
sequenceDiagram
    actor User
    participant LC as Load cell/HX711
    participant ESP as ESP32
    participant Pi as Pi gateway
    participant Q as SQLite outbox
    participant API as FastAPI
    participant DB as Relational DB
    participant Mem as Process-local temp cart
    participant App as Mobile app

    User->>LC: Removes an item
    LC->>ESP: Raw HX711 samples
    ESP->>ESP: Calibrate + 8-sample moving average
    ESP->>Pi: UART SHELF_1: TOTAL=n
    Pi->>Pi: Direct/stable weight match
    alt Matches the one-entry Pi catalog
        Pi->>Pi: Mutate in-memory TempCart
        Pi->>Q: Store POST before send
        Pi->>API: POST /device-telemetry/temp-cart
        API->>DB: Append session_cart_snapshots
        API->>Mem: Overwrite latest payload
        API-->>Pi: HTTP response
        Pi->>Q: Mark sent on 2xx
        Note over API,App: No server-initiated update exists
        loop every 5 s in normal Home flow
            App->>API: GET /device-telemetry/sessions/{id}/temp-cart
            API->>Mem: Read latest
            API-->>App: Cart JSON
        end
        App->>App: Provider notifyListeners; widget rebuild
    else Does not match catalog (including unidentified Milo)
        Pi->>Pi: Mark/retain uncertain detection
        Note over Pi,App: Flow stops; no cart mutation or product update
    end
```

## 19. Architecture gaps

These are observed implementation gaps, not redesign proposals:

- There is no real-time Backend-to-App channel; physical cart UI depends on periodic GET requests.
- MQTT is not implemented anywhere in application source.
- Product recognition now has an optional Edge Impulse camera path and AI/weight fusion, but it is disabled by default, still uses duplicated catalogs, has no ROI-to-slot filtering, and has not completed physical end-to-end validation for all products.
- The current firmware has no door sensor. Pi synthesizes door-open after UART write and treats a timed relay relock as door-close; `STATUS` hardcodes closed/locked.
- Temporary cart has multiple representations. Pi memory drives finalization, backend process memory drives the mobile GET, Redis is write-only for this GET path, and DB snapshots are not used for live recovery.
- Pi restart loses active cart/session/detection state; backend restart loses the live temp-cart response state even though durable snapshots may exist.
- The outbox preserves retry attempts in sequence order but does not block later events behind an earlier failure. The controller also treats queued work as sufficient to advance some session actions before acknowledgement.
- Backend idempotency is absent on telemetry/temp-cart ingestion. Retried requests can append duplicates, and an older replay can overwrite a newer in-memory latest cart because no snapshot-version comparison is performed.
- Device-event correlation duplicate checking is application-level; the database does not enforce correlation uniqueness.
- Backend trusts final item identity and price supplied by Pi and does not decrement cabinet inventory on purchase.
- State definitions and active paths diverge: `ACTIVE` lacks transition rules, `UNLOCKED` is never assigned, `CREATED` is not used by the production creation paths, and no cancellation handler drives `CANCELLED`.
- Default physical finalize leaves an unpaid order, while the normal mobile session flow contains no payment invocation; only auto-pay configuration or the separate demo/external API call completes payment.
- Several cabinet/session/event/telemetry read routes lack user authorization dependencies in their current handlers.
- ESP32 command input uses chunk-level substring matching rather than complete-frame parsing; partial/multiple commands can be misinterpreted, unknown commands are unacknowledged, and the current `TARE` response is ignored by the Pi parser.
- The intended Pi systemd unit references an absent `scripts/run_pi_gateway.sh`.
- The alternate `edge/raspberry_pi_legacy/` prototype is not compatible with the current API path (`/orders/{session_id}/finalize-cart` versus `/sessions/{session_id}/finalize-cart`) and is not connected to the deployed gateway path.

## 20. Evidence

The following table indexes the principal evidence for the report's major conclusions. Line numbers are approximate because they can shift as the repository changes.

| Conclusion | File | Class/function | Approx. lines |
|---|---|---|---:|
| FastAPI assembly and Redis lifecycle | `backend/main.py` | `create_app()`, lifespan | 19-77 |
| Backend DB defaults/configuration | `backend/app/core/config.py` | `Settings` | 7-47 |
| SQLAlchemy engine/session | `backend/app/db/session.py` | engine, `SessionLocal`, `get_db()` | 19-44 |
| Device and mobile auth boundaries | `backend/app/api/deps.py` | `get_current_user()`, `get_current_device_cabinet()` | 21-128 |
| Device-key hashing/verification | `backend/app/core/security.py` | device key and JWT helpers | 50-141 |
| Session enum/relations | `backend/app/models/shopping_session.py` | `ShoppingSessionStatus`, `ShoppingSession` | 12-61 |
| Actual transition map | `backend/app/services/state_machine.py` | `SHOPPING_SESSION_TRANSITIONS`, `transition_shopping_session()` | 47-79, 158-165 |
| Event-driven session transitions | `backend/app/services/device_event_service.py` | `process_event()` | 82-164 |
| Session creation and finalization | `backend/app/services/shopping_session_service.py` | `create_from_dynamic_qr()`, `request_unlock()`, `open_mock_session()`, `finalize_cart()` | 37-229 |
| Order total/items from supplied cart | `backend/app/services/order_service.py` | `create_from_session()` | 55-99 |
| Wallet debit/order/session completion | `backend/app/services/payment_service.py` | `pay_order()` | 56-86 |
| Backend idempotency | `backend/app/services/idempotency_service.py` | `begin_idempotent_request()`, completion helpers | 19-105 |
| Temp-cart write and latest read | `backend/app/api/v1/device_telemetry.py` | `create_temp_cart_telemetry()`, `get_latest_temp_cart_for_session()` | 108-152, 253-267 |
| Process-local live cart behavior | `backend/app/services/temp_cart_telemetry_store.py` | `TempCartTelemetryStore.upsert(), get()` | 32-65 |
| Redis operations and supported keys | `backend/app/core/redis_client.py`; `backend/app/services/live_cache_service.py` | `RedisClient`, `LiveCacheService` | 21-75; 10-75 |
| Pi program composition | `edge/pi_gateway/app.py` | `main()`, `_build_controller()` | 20-93 |
| Pi settings/timeouts/poll intervals | `edge/pi_gateway/config.py` | `Settings` | 61-107 |
| Pi HTTP endpoints/retry/auth | `edge/pi_gateway/backend_client.py` | `BackendClient`, `_request()`, `_device_headers()` | 39-208, 217-372 |
| SQLite outbox semantics | `edge/pi_gateway/durable_queue.py` | `DurableQueue` | 53-278 |
| Pi session/poll/event/finalize flow | `edge/pi_gateway/session_controller.py` | `bootstrap()`, `poll_once()`, `_check_pending_unlock()`, `_handle_weight()`, `_maybe_finalize()` | 59-548 |
| Temp-cart rate/change publishing | `edge/pi_gateway/telemetry_service.py` | `TelemetryService.publish()` | 29-96 |
| Pi working cart | `edge/pi_gateway/temp_cart.py` | `TempCart` | 12-105 |
| Static one-product catalog | `edge/pi_gateway/product_catalog.py` | `PRODUCT_CATALOG` | 8-17 |
| Stable-window/delta matching | `edge/pi_gateway/weight_detection.py` | `StableWeightEngine` | 47-171 |
| UART serialization/reconnect | `edge/pi_gateway/serial_bridge.py` | `SerialBridge` | 28-151 |
| UART accepted messages | `edge/pi_gateway/uart_parser.py` | `parse_uart_line()` | 12-103 |
| ESP32 sampling/commands/messages | `firmware/esp32_node_1/main/esp32_node.c` | shelf config, `shelf_uart_task()`, `read_lock_pi()` | 15-73, 141-246 |
| UART electrical/config parameters | `firmware/esp32_node_1/components/pi_uart/pi_uart.c`; `include/pi_uart.h` | `init_uart()`, constants | 7-25; 8-12 |
| Relay-only lock implementation | `firmware/esp32_node_1/components/lock/lock.c` | `lock_init()`, `lock_open()`, `lock_close()` | 9-26 |
| HX711 reads and timeout behavior | `firmware/esp32_node_1/components/hx711/hx711.c` | `hx711_read_raw()`, `hx711_read_weight()` | 24-102 |
| Mobile REST/token-refresh behavior | `mobile/lib/core/network/api_client.dart` | `ApiClient` interceptors/refresh | 10-17, 44-100, 168-221 |
| Mobile API path catalog | `mobile/lib/core/constants/api_endpoints.dart` | `ApiEndpoints` | 1-96 |
| Mobile session/live cart polling | `mobile/lib/features/session/presentation/providers/session_provider.dart` | `loadCurrentSession()`, `refreshLiveData()`, `startPolling()` | 59-105, 167-180 |
| Mobile QR-to-unlock path | `mobile/lib/features/qr/presentation/screens/qr_scanner_screen.dart`; `session_provider.dart` | scan handler; `requestUnlock()` | 51-70; 208-250 |
| Normal home polling/UI binding | `mobile/lib/features/home/presentation/screens/home_screen.dart` | `_bootstrap()`, active-session body | 42-53, 748-758 |
| Separate simulated cart/Milo | `mobile/lib/features/demo/data/demo_api_service.dart`; `demo_provider.dart` | fixture, local cart mutation | 16-45; 141-187 |
| Backend single-worker launch | `backend/entrypoint.sh` | Alembic then Uvicorn | 4-11 |
| Pi systemd missing script reference | `deploy/systemd/smart-vending-pi-gateway.service` | `ExecStart` | 10 |
