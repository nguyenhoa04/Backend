# Realtime cart latency

Normal cart updates are driven by confirmed `product_interaction`, not by a
second temporary-cart HTTP request. Existing SKU/calibration, Sensor Fusion,
bundle atomicity, backend pricing, final reconciliation, payment, and authenticated
`temp_cart.updated`/lifecycle WebSocket behavior are retained.

## Old versus new flow

Old: weight settling, then inference/fusion, then FIFO HTTP (possibly behind
telemetry or fixed retries), then product and snapshot broadcasts.

New: a significant raw change starts one speculative fresh interaction frame
while weight settles. A stable WeightEvent adopts a fresh compatible result;
fusion confirms it, the ledger/cart commit, and P0 product evidence immediately
wakes its HTTP worker. FastAPI commits the complete bundle transaction and
broadcasts the backend-priced cart on the existing WebSocket. Flutter replaces
the visible snapshot synchronously; REST polling remains disconnected fallback.

There is still exactly one persistent EIM instance and one inference queue.
`VISION_BURST_FRAMES=1`, baseline/final voting, and `ACTIVE_SHELVES` are unchanged.
Speculation is enabled only for the one-frame shopping path, after a valid
session baseline, on active shelves. Repeated raw samples do not repeatedly
infer. Sign/reference changes invalidate a preview; reuse also checks age,
previous inventory, frame timestamp, and the stable delta. A preview must pass
all existing fusion checks, otherwise a normal fresh frame is requested.
No cart mutation occurs from raw weight, vision alone, or a speculative result.

Unique stock/cart-bounded quantity completion now precedes visual retry for
stable-frame aggregate weight mismatches. Failure still requires fresh-frame
voting/review, never a nearest-weight guess. A stale or incomplete preview can
add one normal frame; hard occlusion cases are allowed to take longer.

## Durable delivery

- P0: product interaction, door close, cart ready, finalize. Unlock/door-open/
  unlock-failure events are also P0 because they establish required session state.
- P1: fallback temporary-cart snapshots.
- P2: raw weight, hardware, heartbeat/other device telemetry.

P0 has a dedicated HTTP worker. A second worker delivers P1 before P2, so even
an already-running slow snapshot/telemetry request cannot occupy the commerce
HTTP worker. Both workers share the persistent SQLite outbox; atomic claims
prevent duplicate sends, and startup recovers abandoned in-flight claims.

Pending weight/hardware/cart snapshots are coalesced by cabinet/device/session/
type. Superseded rows remain auditable. In-flight snapshots and all durable
product children are never coalesced. Timestamp-only changes do not trigger
new weight/hardware pushes; existing scheduled refreshes still occur.

Commerce ordering is per session, not global. Retry-delayed or rejected P0
events block dependent same-session commerce/fallback delivery, protecting
against unsafe checkout or a snapshot hiding a rejected movement. Old-session
failures do not block a new session, including when the batch limit is small.
Independent hardware telemetry is not subject to commerce ordering.

Network errors, HTTP 408/429/5xx, and explicit in-progress idempotency conflicts
retry at 250ms, 500ms, 1s, 2s, 4s, then a 5s cap by default. The existing queue
retry setting can select a smaller base, including zero for tests. Numeric
Retry-After is respected up to 60 seconds. Existing max-attempt settings remain.
Other HTTP 4xx are persisted as `dead_letter` with status/body/reason, not
automatically retried. Exhausted transient requests retain the existing `failed`
status. Inspect/reconcile quarantined requests before deliberate operator replay;
there is intentionally no automatic business-error bypass.

Matching fallback snapshots persist immutable recovery evidence without
rewriting/rebroadcasting event-owned SessionCart. Conflicting snapshots return
409. Legacy/no-event sessions retain snapshot fallback behavior. REST/WebSocket
reconnect reads prefer the persistent SessionCart. Existing backend order creation
and payment semantics remain unchanged; a quarantined finalize error is never
returned to the gateway as a successful order.

An exact matching idempotency request can recover after a backend restart
between the product/cart commit and HTTP response completion, but only when
the persisted correlated DeviceEvent proves the effect. Conflicting bodies
remain 409; neither quantity nor payment/order creation is reapplied.

## Trace contract

Product evidence carries `latency_trace` timestamps (Unix UTC milliseconds):
physical raw trigger, stable WeightEvent creation, vision completion, fusion
confirmation, and durable enqueue. Values persist with pending evidence/ledger
and request JSON. Retry attempts do not rewrite that JSON or its idempotency hash.
HTTP attempt start and original enqueue time are carried in request headers.

FastAPI adds received/cart-committed timestamps and local backend duration.
`temp_cart.updated` retains `type`, `session_id`, `cart`, and `data`, with optional
top-level `trace` metadata. It includes `event_id`, `fusion_to_backend_ms`,
`backend_ms`, and `websocket_broadcast_at_unix_ms`. Multi-SKU groups broadcast
only after the last child commits the complete cart. Slow sockets are sent
concurrently and disconnected after a bounded 250ms send timeout.

Flutter logs after accepting the snapshot into provider state:

```
LATENCY_TRACE event=... fusion_to_backend_ms=... backend_ms=... websocket_ms=... total_ms=... flutter_snapshot_applied_at_unix_ms=...
```

Backend `websocket_ms` measures local serialization/fanout. Flutter
`websocket_ms` measures broadcast-to-state-application across hosts; `total_ms`
starts at the physical raw trigger (stable-event creation when no preview exists).
Cross-host values require synchronized Pi/backend/phone clocks. Backend local
duration is measured with a monotonic clock. State application is not a claim
about the exact display pixel-render time; rendering normally follows next frame.

## Validation and hardware targets

Python: 458 passed. Flutter: 17 passed. `git diff --check`: passed.
Coverage includes ordering, terminal quarantine, transient backoff, stale-session
isolation, coalescing, slow telemetry/snapshot isolation, immediate traced cart
broadcasts, stale snapshot rejection, idempotency crash recovery, speculative
reuse/discard/idle behavior, early controller submission, cancellation safety,
and existing bundle/reconciliation/payment/recovery tests.

The LAN target is fusion-to-app under 200–300ms, and normal physical movement
to app around 700–1000ms. These are targets, not measured results from this host.
On the Pi verify frame/weight overlap, actual camera/frame timestamps, loadcell
settling/sample rate, model runtime, LAN tails, hand occlusion, simultaneous
shelves (still serialized), phone rendering, and network/power interruptions.
The current single-process backend WebSocket registry still needs shared pub/sub
if deploying multiple Uvicorn processes; no unrelated infrastructure was added.

## Changed files

Gateway: `backend_client.py`, `backend_event_sync.py`, `durable_queue.py`,
`edge_event_processor.py`, `inference_scheduler.py`, `models.py`,
`sensor_fusion.py`, `session_controller.py`, `shelf_vision.py`,
`telemetry_service.py`, `weight_event_detector.py` under `edge/pi_gateway/`.

Backend: `api/v1/endpoints/device_events.py`, `device_telemetry.py`,
`session_cart_realtime.py`, and `services/device_event_service.py`,
`session_cart_realtime.py` under `backend/app/`.

Flutter: `features/sessions/data/models/live_temp_cart_model.dart`,
`data/services/session_cart_realtime_service.dart`,
`presentation/providers/session_provider.dart` under `mobile/lib/`.

Tests: `edge/pi_gateway/tests/test_realtime_delivery.py`,
`test_interaction_bundles.py`, `test_live_shopping_path.py`,
`test_weight_guided_recovery.py`; `backend/tests/test_realtime_latency.py`,
`test_session_cart_realtime.py`; `mobile/test/session_cart_live_test.dart`,
`session_realtime_transport_test.dart`.

Docs: this file, `interaction-bundles.md`, `two-shelf-vision-architecture.md`.
No database migration or new environment variable is required. Existing unrelated
worktree changes were preserved; test startup updates the already-dirty demo DB.
