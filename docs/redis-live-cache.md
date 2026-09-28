# Redis Live Cache

Redis is an optional live/cache layer for the smart vending backend. It improves read performance for dashboard-style latest telemetry views, but it is not the durable source of truth.

## Source Of Truth

The database remains authoritative for:

- users
- wallets and wallet ledger
- QR access tokens
- shopping sessions
- orders and payments
- device events
- raw device telemetry
- session cart snapshots
- the current session cart and confirmed `product_interaction` device events

Redis stores only latest live values. If Redis is unavailable, telemetry and cart writes still persist to the database.

The Pi's SQLite event ledger and durable HTTP queue are separate from Redis. They provide edge evidence and retry/restart recovery; Redis never replaces them.

## Cached Data

Current live cache entries:

- latest hardware status per cabinet/device
- latest weight telemetry per cabinet/device
- latest temp cart per session
- latest device heartbeat/status payload

## Keys

Keys use `REDIS_KEY_PREFIX`, default `smart_vending`:

- `{prefix}:device:{device_id}:hardware_status`
- `{prefix}:device:{device_id}:weight:latest`
- `{prefix}:device:{device_id}:shelf:{shelf_id}:weight:latest`
- `{prefix}:session:{session_id}:temp_cart:latest`
- `{prefix}:device:{device_id}:heartbeat`

`device_id` currently maps to cabinet UUID until a separate device model exists.

## TTL

Every live cache write uses `LIVE_CACHE_TTL_SECONDS`, default `300`. Expiry is intentional because live data should disappear when devices stop reporting.

## Configuration

```env
REDIS_ENABLED=false
REDIS_URL=redis://localhost:6379/0
REDIS_CONNECT_TIMEOUT_SECONDS=1.0
REDIS_SOCKET_TIMEOUT_SECONDS=1.0
REDIS_KEY_PREFIX=smart_vending
LIVE_CACHE_TTL_SECONDS=300
```

Redis is disabled by default. Enabling Redis is optional and should not affect core business flows.

## Local Redis

Run Redis locally with Docker:

```bash
docker run --rm -p 6379:6379 redis:7-alpine
```

Then set:

```env
REDIS_ENABLED=true
REDIS_URL=redis://localhost:6379/0
```

## Endpoints

Admin/operator live reads:

- `GET /api/v1/live/devices/{device_id}/hardware-status`
- `GET /api/v1/live/devices/{device_id}/weight`
- `GET /api/v1/live/sessions/{session_id}/temp-cart`
- `GET /api/v1/live/health/redis`

Cache reads return `{ "cache_hit": false, "data": null }` on miss.

## Failure Behavior

Write flow:

1. Persist telemetry/cart data to database.
2. Update process-local in-memory latest cache.
3. Best-effort write to Redis.

If the Redis write fails, the request still succeeds after DB persistence. Redis failures are logged and treated as cache misses.

## Future Options

- Redis Pub/Sub for live dashboard fanout
- Redis Streams for live telemetry replay windows
- admin realtime dashboard
- rate limiting and abuse controls
