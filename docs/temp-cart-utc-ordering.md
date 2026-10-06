# Realtime TempCart UTC ordering fix

## Root cause and scope

SQLite returns `SessionCart.updated_at` without tzinfo, even though that value is
UTC. Previously, API/WebSocket serialization omitted the timezone and Flutter
parsed it as device-local time. On a UTC+07 device, `11:07:58` incorrectly became
`04:07:58Z`, so a newer persisted product-event cart could look older than an
aware fallback snapshot and be discarded.

`SessionCartService.get_response()` now attaches UTC to naive persisted values
before building the response. `TempCartTelemetryResponse` also normalizes every
timestamp to aware UTC at the shared response boundary. This covers persisted
carts, legacy telemetry fallback, REST, initial/reconnect WebSocket snapshots
and broadcasts. A naive value uses `replace(tzinfo=UTC)`, never a local-time
conversion; an aware value uses its actual instant. JSON emits `Z`.

Flutter appends `Z` before parsing legacy timezone-less timestamps and converts
all parsed/comparison timestamps to UTC. Product-event ownership is evaluated
before timestamp ordering: an `event:` snapshot replaces a fallback even when
SQLite's second-resolution timestamp looks older than the fallback's receive-time
with milliseconds. Once event-owned, the cart cannot be overwritten by any
telemetry/fallback snapshot, even one carrying a later receive-time. Between
snapshots of the same authority, older timestamps are rejected and equal-time
product events still apply, preserving fast PICKUP/RETURN. Delayed REST responses
from a previous watched session are ignored. Backend pi_event precedence is
unchanged; fallback cannot overwrite the persistent event cart.

The precision regression was reproduced before fixing it: empty fallback at
`11:38:59.800Z` caused confirmed pickup at `11:38:59Z` to log `older_snapshot` and
leave `SessionActiveScreen` empty. A widget regression now verifies pickup renders
immediately, same-second return removes the item, and later fallbacks cannot erase
or resurrect it. The actual WebSocket transport test covers the same precision
case, reconnect ownership, and rejection of an older authoritative replay.

The WebSocket service logs message types and malformed-message errors with a
stack trace, retaining the socket for subsequent valid messages. No price,
interaction, payment, inference, fusion or delivery behavior is changed. There
are no new environment variables, database migrations or WebSocket fields.

## Changed files

- `backend/app/schemas/temp_cart_telemetry.py`
- `backend/app/services/session_cart_service.py`
- `backend/app/services/session_cart_realtime.py`
- `backend/tests/test_cart_timestamp_ordering.py`
- `mobile/lib/features/sessions/data/models/live_temp_cart_model.dart`
- `mobile/lib/features/sessions/data/services/session_cart_realtime_service.dart`
- `mobile/lib/features/sessions/presentation/providers/session_provider.dart`
- `mobile/test/session_cart_live_test.dart`
- `mobile/test/session_realtime_transport_test.dart`
- `docs/temp-cart-utc-ordering.md`

## Validation

- Full Python suite: **484 passed** (6 new timestamp regressions).
- Full Flutter suite: **30 passed**, including immediate widget updates despite
  fallback timestamp precision, late-session REST isolation and actual socket
  reconnect/ownership regressions.
- `git diff --check`: clean.

Coverage includes actual SQLite naive datetime, aware UTC API output,
initial/reconnect persisted snapshots over stale cache, UTC/+07 equivalence,
immediate socket PICKUP/RETURN, same-second event updates, stale/equal fallback
rejection, later fallback rejection, previous-session isolation, and an actual
socket reconnect with malformed-message diagnostics.
Existing Pi, bundle, recovery, delivery and payment tests remain passing.

## Expected hardware/application diagnostics

After deployment of both backend and Flutter, a confirmed pickup should produce:

```text
WS_CART_BROADCAST session=<id> quantity=1 updated_at=2026-10-03T11:07:58+00:00 subscribers=1
WS_MESSAGE_RECEIVED type=temp_cart.updated
WS_CART_APPLIED session=<id> quantity=1 updated_at=2026-10-03T11:07:58.000Z
```

Return follows the same flow with the updated quantity (e.g. 0). The API payload
contains `updated_at: "2026-10-03T11:07:58Z"`. A stale delayed/reconnect snapshot
instead logs:

```text
WS_CART_IGNORED reason=older_snapshot current=<UTC timestamp> incoming=<UTC timestamp> source=<websocket|rest>
```

A reconnect normally logs `temp_cart.connected`, then `temp_cart.snapshot`, then
the applied cart. Parsing failures log `WS_MESSAGE_PARSE_ERROR` with a stack trace
instead of being silently swallowed. Broadcast and app logs can interleave across
processes; compare their session IDs/timestamps, not console line order.

Connection diagnostics include `WS_CONNECTING session=... url=...`,
`WS_CONNECTED`, `WS_DISCONNECTED`, `WS_CONNECT_FAILED` and `WS_CONNECTION_ERROR`.
No access token is logged. Non-authoritative fallbacks log
`WS_CART_IGNORED reason=non_authoritative_snapshot`; late previous-session REST
responses log `reason=wrong_session`.

For a running `flutter run` demo, use **hot restart (`R`)**, rather than just hot
reload, to recreate provider state and the authenticated socket. Initial
`temp_cart.snapshot` should render the backend's current cart without requiring
another pickup or door-close event. Check `WS_CONNECTING` points to the same
backend as REST if no snapshots arrive.

Real Pi/phone testing is still required to verify UTC output and immediate pickup/
return display on the deployed LAN, especially a phone configured for UTC+07 and
after WebSocket reconnect. No real hardware was operated by these tests.
