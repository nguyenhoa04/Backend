# Realtime session and payment lifecycle

The authenticated `/api/v1/ws/sessions/{session_id}/temp-cart` connection now
also carries lifecycle snapshots. Cart delivery is unchanged:
confirmed pickup/return -> local TempCart -> durable evidence and snapshot ->
`temp_cart.updated` -> immediate Flutter cart update.

## State transitions

```text
shopping
  -> finalizing (door close; stabilize shelves and reconcile inventory)
  -> pending_checkout (reconciliation complete; cart_ready; order created)
  -> payment_processing (AUTO_PAY_ON_FINALIZE or existing manual wallet payment)
     -> completed (wallet payment succeeded)
     -> payment_failed (session remains pending_checkout, order remains unpaid)
        -> top-up / manual retry -> payment_processing -> completed
```

Progress states do not add database enum values or alter the state machine.
`status` is presentation progress; `session_status` and `payment_status` are
the actual persisted business states. `finalizing` never creates an order or
completes a session. Unresolved physical evidence blocks finalization on the
Pi and at the backend finalize endpoint. The existing confirmed-empty-cart,
zero-charge session completion remains unchanged; no paid order is invented.

With `AUTO_PAY_ON_FINALIZE=false`, an unpaid order remains `pending_checkout`
until the customer uses the existing payment flow. No new configuration or
database migration is required. Backend catalog prices remain authoritative.

## WebSocket contract

Authentication is unchanged except for an opt-in boolean:

```json
{"type":"authenticate","access_token":"<JWT>","include_lifecycle":true}
```

The server still sends `temp_cart.connected` and any `temp_cart.snapshot`.
Lifecycle-enabled connections then receive `session.status.snapshot`, rebuilt
from existing session/order/payment-attempt/hardware-telemetry records. Later
updates use `session.status`:

```json
{
  "type": "session.status",
  "session_id": "<session UUID>",
  "data": {
    "session_id": "<session UUID>",
    "status": "payment_failed",
    "session_status": "pending_checkout",
    "order_id": "<order UUID>",
    "order_code": "ORD-...",
    "final_amount": "12000.00",
    "payment_status": "unpaid",
    "failure_code": "insufficient_balance",
    "failure_reason": "Insufficient wallet balance.",
    "updated_at": "<UTC ISO timestamp>",
    "session": "<complete ShoppingSessionResponse object>",
    "order": "<complete OrderResponse object or null>"
  }
}
```

Clients without the opt-in continue receiving only the original cart protocol.
The owning user or staff can read the same snapshot at
`GET /api/v1/sessions/{session_id}/lifecycle`. Flutter uses this only for initial
bootstrap and disconnected-WebSocket fallback, not normal lifecycle polling.

## Flutter behavior

`SessionActiveScreen` displays `Checking cart...` while reconciling and
`Processing payment...` while paying. Failures remain visible with the backend
reason and links to the existing order/retry and wallet top-up screens.
Only authoritative completed/paid evidence navigates automatically to
`/orders/{order_id}`, seeding the existing order screen with backend order data.
Empty zero-charge completions go to the existing session-results screen.
Duplicate snapshots navigate once; older snapshots cannot undo completion.

## Durability and recovery

Hardware progress uses the existing durable HTTP outbox and backend raw
telemetry. Order/payment snapshots are derived from committed SQL records,
not from a new ephemeral status cache. Reconnecting after payment failure or
completion therefore recovers the true state even when the original broadcast
was missed. A restart before an atomic payment commit leaves an unpaid order;
a matching persisted processing attempt can be resumed with its original key.

Finalization/payment retries may recover an interrupted HTTP idempotency record
only when the same request hash and matching durable order/attempt/transaction
prove the operation. Recovery does not recreate cart snapshots, orders,
inventory movements or wallet purchases. Failed automatic attempts are not
charged again on replay; customer retry uses the existing new-attempt flow.
Network delivery failures do not undo committed business transactions.

Logs include `SESSION_STATUS_BROADCAST`, `FINAL_RECONCILIATION_STARTED`,
`FINAL_RECONCILIATION_COMPLETED`, `PAYMENT_PROCESSING`, `PAYMENT_FAILED`,
and `SESSION_COMPLETED`.

## Changed files for this lifecycle implementation

- Backend: `app/api/idempotency.py`; `app/api/v1/endpoints/device_events.py`,
  `device_telemetry.py`, `payments.py`, `session_cart_realtime.py`, `sessions.py`;
  `app/repositories/payment_attempt_repository.py`, `order_repository.py`;
  `app/schemas/session_lifecycle.py`;
  `app/services/session_lifecycle_service.py`, `session_cart_realtime.py`,
  `shopping_session_service.py`, `payment_service.py`, `device_event_service.py`;
  `tests/test_session_lifecycle_realtime.py`.
- Gateway: `edge/pi_gateway/session_controller.py` and
  `edge/pi_gateway/tests/test_two_shelf_vision.py`.
- Flutter: `mobile/lib/core/network/api_endpoints.dart`;
  `features/orders/presentation/screens/order_detail_screen.dart`;
  `features/sessions/data/models/session_lifecycle_model.dart`,
  `data/repositories/session_repository.dart`,
  `data/services/session_cart_realtime_service.dart`,
  `presentation/providers/session_provider.dart`,
  `presentation/screens/session_active_screen.dart`;
  `mobile/test/session_cart_live_test.dart`, `session_lifecycle_test.dart`,
  `session_realtime_transport_test.dart`.
- Documentation: this file and `docs/two-shelf-vision-architecture.md`.

## Validation and limitations

Final automated validation: `python -m pytest -q` passed **314 tests**;
`flutter test` passed **15 tests**; `flutter analyze` and `git diff --check`
completed cleanly.

Regression coverage includes pre-close cart updates, reconciliation progress,
order creation, successful and failed automatic payment, manual payment retry,
WebSocket and REST ownership, reconnect recovery, interrupted idempotency
acknowledgements, resumed processing attempts, duplicate replay, Flutter order
navigation, failure/top-up UI, disconnected fallback, and real local WebSocket
message decoding. Existing camera, fusion, ledger, baseline and final-inventory
tests remain in the full suite.

The existing WebSocket registry is single-process. Multi-worker deployment
would still require a shared fan-out transport. Real Raspberry Pi cameras/EIM,
HX711/UART and a physical door-close/payment run require hardware validation.
