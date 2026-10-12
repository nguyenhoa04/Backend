# Wallet balance guard, realtime warnings and safe retry

Implementation branch: `feat/wallet-balance-guard-realtime`.
Base branch: `refactor/restructure-monorepo-v2`.
Both still point to base commit `5fd1434b62d48dcc54d370c9b0dd15415f8b2212`; changes are uncommitted.
The feature branch was created and verified before editing. Existing `.DS_Store`,
`backend/smart_vending_demo.db`, dirty `firmware` submodule and untracked root
`smart_vending_demo.db` were preserved. No database migration, live database operation,
deployment, commit, push or PR was performed.

## Behavior and design decisions

1. **Unlock:** `MIN_WALLET_BALANCE_TO_UNLOCK=50000` defaults to 50,000 VND and is
   configurable as a nonnegative integer. Both static and dynamic QR authorization
   require an active VND wallet and the configured minimum. Authorization does not
   reserve money. A user and cabinet may each have at most one active session.
   User/cabinet/wallet locks cover validation and creation; dynamic QR validation is
   refreshed under the user lock. Token consumption and the authorized session
   commit together. Rejections create no authorized session or physical command.
   The existing `/sessions/open` mock endpoint remains a simulation with no physical
   unlock or minimum-wallet requirement; it now also serializes one-session checks.

2. **Unpaid orders:** positive-value `confirmed` or `completed` orders whose payment
   status is `unpaid` or `failed` require settlement. Cancelled, paid, refunded,
   unconfirmed drafts and zero-value orders do not block as debts. Old debts do not
   expire silently. Existing active-session guards remain independent: a stale
   physical session requires the repository's cancellation/recovery procedure;
   this change never assumes a cabinet is closed or deletes that session.

3. **Money:** existing `Decimal` and `Numeric(12, 2)` representations and serialized
   Decimal strings are preserved. New wallet movements reject fractional VND.
   The new Flutter balance model accepts whole VND, including strings ending in
   `.00`, without rounding fractional records. Product creation/update reject
   fractional prices rather than assuming catalog data uses whole VND. Catalog
   responses report legacy fractions through optional `pricing_issue` without
   changing them. New pickups and cart/inventory pricing refuse those prices;
   existing fractional cart records require review and are never truncated.

4. **Authoritative warnings:** the Backend reads the committed CONFIRMED cart total,
   wallet balance and ledger revision in one SQL statement. It calculates
   `shortfall_amount = max(cart_total - wallet_balance, 0)` and
   `insufficient_balance = shortfall_amount > 0`. Missing wallets are represented
   by a nullable balance and zero available funds. Flutter only renders these new
   authoritative warning fields. Existing legacy telemetry UI projections remain
   compatible; they never become the basis for a financial warning. Sensor Fusion,
   event-group validation, commerce versions and deduplication remain unchanged.

5. **Realtime/versioning:** confirmed pickups and returns publish `session.balance`
   over the existing authenticated cart socket. Committed top-ups publish immediately
   for active sessions through the same service. Clients opt in with
   `include_balance: true`; old clients receive their existing messages unchanged.
   A reconnect receives `session.balance.snapshot`; REST supplies the same projection.
   The revision is the pair `(cart_version, wallet_version)`, where wallet version is
   the count of the existing, indexed wallet ledger rows. Flutter rejects duplicates,
   foreign sessions and any revision that regresses either component. A top-up never
   changes cart versions. This assumes the existing ledger remains append-only;
   no supported API prunes ledger rows or edits balances outside ledger services.
   A broken delivery cannot undo a committed top-up, and reconnect reconstructs
   balance state from the database. Timed-out/failed sends remove the subscription
   and close the socket with code 1013. The active Flutter screen also refreshes
   authoritative cart, balance and lifecycle state every 15 seconds while connected,
   preserving the same version guards. Delivery cannot leave an apparently connected
   screen indefinitely stale.

6. **Door-close/payment:** physical closure and all reconciliation/sequence/lock/cart
   assertions run as before. Once they succeed, the reconciled order and inventory
   sale are durable even when payment fails. Expected failed payment attempts retain
   their codes/messages; the session stays pending checkout. An inner payment
   savepoint rolls back financial writes on validation/conflict failure. Unexpected
   finalization failures retain the existing outer rollback safeguard. Review,
   awaiting-events and unresolved door-close evidence block charging; there is no
   new bypass or automatic payment following top-up. Legacy `door_closed` flags are
   hints: an empty closure requires an empty Backend cart, complete confirmed groups,
   no unresolved durable close events, no unpaid order and no blocking checkout phase.
   A confirmed 12,000 VND cart with a 100 VND wallet remains pending checkout even
   when the client incorrectly sends `empty_cart: true`.

7. **Retry/recovery:** existing `/payments/orders/{order_id}/pay` pays the same order.
   It never repeats Pi reconciliation or order/inventory creation. SQLite obtains
   its writer using a no-op UPDATE before checking mutable state; PostgreSQL uses
   row locks. Wallet movement locks also protect direct service callers and refresh
   cached balances. Existing unique order/session, purchase/order and idempotency
   constraints remain defense in depth. No new models or migrations were needed.
   Success advances the genuine checkout lifecycle version/state to completed;
   failure advances checkout failure state without changing cart versions. Historical
   immutable SESSION_FINAL evidence and historical payment-failure receipts remain
   historical. GET/replayed POST SESSION_FINAL project current settlement only when
   the session is completed and a matching completed purchase ledger row verifies
   payment. A refunded order also requires its matching completed refund credit.
   The Pi asynchronously refreshes its durable failed/pending-payment acknowledgment,
   then the existing closed/locked checkout gate releases on verified `COMPLETED`.
   It does not recalculate reconciliation, replace the order or debit again.

8. **Mobile payment keys:** pending keys are persisted before the HTTP request in
   the existing secure storage (with its existing development temp-file fallback).
   Timeouts, connection errors, server errors and in-flight conflicts reuse the key,
   including after provider/app restart. Success or a definitive business rejection
   ends the attempt; the next attempt receives a new key. Duplicate taps are guarded.
   Failed local key cleanup does not invalidate the authoritative Backend result.
   The order and ledger guards still prevent a second deduction if local storage is
   cleared. Auth records and payment-key maps use separate atomic secure-storage
   writes. Operations serialize across TokenStorage instances; fallback writes use
   an atomic flushed-file rename. A fallback namespace takes precedence until safely
   migrated. Unreadable secure namespaces abort instead of overwriting unknown data.
   Pending payment keys survive logout/credential clearing. Production persistence
   depends on the platform's secure-storage setup; the development temporary-file
   fallback can be evicted by the OS. Serialization covers the app's existing single
   Dart isolate, not independent app processes.

9. **Processing-error recovery:** a pre-order failure rolls back order, inventory and
   financial work and returns `RETRYABLE_FAILURE` (HTTP 202), leaving the session in
   `finalizing`. The existing Pi outbox retries the identical final ID/payload and
   repeats every evidence barrier before processing. Recoverable old `PAYMENT_FAILED`
   records without an order are advertised as retryable, and Pi requeues their SENT
   payload. Orphan order/purchase evidence requires review. Earlier reasons remain
   in `failure_history`; immutable physical evidence is unchanged. Inventory/config
   problems must be corrected through existing administrative workflows. Review
   failures stay blocked; this is not an automatic review override.

10. **Legacy debt settlement:** the payment service accepts positive confirmed or
    completed unpaid orders, matching the unlock debt policy. Session-bound debts
    still require a payable/closed session and complete confirmed event groups.
    Inconsistent closed sessions have an admin-only, idempotent repair API. It requires
    closed/locked telemetry received after closure, matching Backend cart quantities,
    no unresolved evidence/review, no committed purchase and no conflicting active
    session. It changes only the session's payable phase, records actor/reason through
    existing idempotency records and neither forgives debt nor charges money. Review
    cases need the existing reconciliation/operator workflow before settlement.

11. **External top-ups:** the order screen's existing five-second refresh now loads
    the wallet as well as the order, enabling retry after another device/API tops up.
    Active shopping receives immediate balance events, with the 15-second resync as
    fallback. Flutter's cached eligibility is advisory; Backend performs the final
    locked/atomic funds validation.

## API contracts

| Unlock error | HTTP | Details |
| --- | --- | --- |
| `WALLET_NOT_FOUND` | 404 | `balance: null`, configured `required`, `currency` |
| `INSUFFICIENT_BALANCE_TO_UNLOCK` | 409 | `balance`, configured `required`, `shortfall_amount`, `currency` |
| `UNPAID_ORDER_EXISTS` | 409 | `balance`, unpaid amount as `required`, `order_id`, `currency` |

The existing `success`, `detail`, `error.code`, `error.message`, `error.details`
envelope is reused. Flutter shows Vietnamese top-up/settlement instructions.
Dynamic authorization rejection records a terminal idempotent error; after fixing
funding, use a new request key with the same still-valid, unconsumed QR token.

`GET /api/v1/sessions/{session_id}/balance` is authenticated and owner/staff scoped.
The socket opt-in snapshot/update and REST response contain:

```json
{
  "session_id": "session UUID",
  "cart_version": 2,
  "wallet_version": 1,
  "wallet_balance": "50000.00",
  "cart_total": "60000.00",
  "shortfall_amount": "10000.00",
  "insufficient_balance": true
}
```

The banner displays the balance, temporary total and shortfall and offers top-up.
A return or sufficient top-up removes it automatically without dialogs.

`GET /api/v1/sessions/{session_id}/session-final` uses cabinet-bound device auth and
returns the current verified settlement acknowledgment. Replayed POST exposes the
same projection without changing the stored historical receipt. Optional
`historical_ack_state` explains an advanced settlement state. Pi network polling runs
off the UART loop and persists a successful acknowledgment in the existing outbox.

`POST /api/v1/payments/orders/{order_id}/repair-for-settlement` requires an admin
token, `Idempotency-Key` and `{"reason": "Verified legacy state inconsistency"}`.
Successful repair records `actor_id`, reason, previous/current session status and
order/payment identity. The customer then pays the existing order using the normal
payment endpoint and a new attempt key. Unsupported physical/review cases return 409.

## Audit findings and fixes

| Finding | Root cause | Fix and main files |
| --- | --- | --- |
| P1-1: Pi gate after payment retry | SENT finalization replayed historical payment failure forever | Verified current settlement projection and asynchronous durable Pi acknowledgment refresh; `session_finalization_service.py`, `sessions.py`, `edge/pi_gateway/backend_client.py` |
| P1-2: Legacy empty closure | Client flags could complete a confirmed nonempty cart | Backend cart/group/debt/review checks before empty completion; `device_event_service.py` |
| P2-1: Terminal pre-order failures | Processing/inventory failures were sealed as payment failures without a payable order | `RETRYABLE_FAILURE`, immutable outbox replay, legacy SENT recovery and failure history; finalization service and Pi Backend client |
| P2-2: Unpayable legacy debts | Unlock blocked completed debts while payment allowed only confirmed orders | Same payable order states and an audited admin repair route with physical/cart safeguards; `payment_service.py`, payment schema/endpoint |
| P2-3: Connected stale socket | Failed subscribers were dropped without closing; connected clients skipped REST recovery | Socket close 1013 and periodic authoritative resync even while connected; realtime service, Flutter session provider/screen |
| P2-4: Disabled retry after remote top-up | Order refresh returned before refreshing wallet | Five-second order/wallet refresh; Flutter order detail screen |
| P2-5: Storage races | Whole-store RMW could restore old credentials or discard partial payment-key writes | Serialized atomic separate namespaces, fail-closed reads and atomic fallback journal; `token_storage.dart` |
| P2-6: Fractional catalog prices | Product APIs accepted fractions while cart serialization used integers | Whole-VND validators, optional legacy catalog report and explicit pricing rejection; product schema, cart/inventory services |

Both P1 findings are covered by passing regression tests. The simulated end-to-end
test uses the real Backend API, Pi event ledger/outbox/coordinator/controller and a
mock UART/camera baseline. It verifies an insufficient payment, successful same-order
retry, one purchase/order, Pi gate release and the next funded customer's normal
baseline-gated UART unlock, with and without a Pi restart. This does not establish
physical acceptance on a real cabinet.

## Validation

| Check | Original feature baseline | Audit-fix baseline | Audit-fix final |
| --- | --- | --- | --- |
| `.venv/bin/python -m pytest -q -rs` (Backend and Pi Gateway) | 759 passed, 26 skipped | 805 passed, 26 skipped | 826 passed, 26 skipped |
| `flutter test --reporter expanded` | 34 passed | 42 passed | 49 passed |
| `flutter analyze` | Not separately recorded | Not rerun before editing | No issues |
| `git diff --check` | Clean code baseline | Preserved dirty tree | Passed |

After resuming the interrupted task, the focused Backend/Pi audit and checkout suite
passed again (73 tests), as did Flutter audit/payment-retry coverage (11 tests).

Before fixes, the audit regressions reproduced eight failures in Backend checks and
four behavioral failures in Flutter checks. Additional red/green tests cover incomplete
legacy confirmed groups, unreadable storage namespaces, atomic credential fallback,
old pre-order SENT acknowledgments and verified refunds before Pi receives settlement.
New audit tests are in `backend/tests/test_wallet_audit_regressions.py`,
`mobile/test/wallet_audit_regressions_test.dart`, and Pi `tests/test_checkout.py`.

New tests cover 0 / 49,999 / 50,000 / above-minimum balances, configurable thresholds,
missing wallets, actual unpaid/settled order states, both QR flows, no session/token
side effects on rejection, concurrent static/dynamic authorization across users and
cabinets, confirmed pickups/returns, top-ups without cart-version changes, duplicate
interactions, socket reconnect and REST recovery, owner authorization, insufficient
payment retaining an order/attempt, validation failure after wallet flush, same-order
retry, payment-commit/lost-response recovery with fresh Backend sessions, concurrent
same/different payment keys, concurrent credits, review safeguards, fractional VND
rejection, Flutter stale/duplicate/wrong-session handling, banner rendering/removal,
Vietnamese errors, app/provider restart and persisted request keys.

Regression tests still exercise the existing purchase/finalization/recovery/Sensor
Fusion/Pi workflows. Physical-unlock fixtures were explicitly funded for the new
precondition; insufficient-checkout fixtures now exceed an eligible opening balance
or simulate separate wallet spending after unlock. Existing rollback tests for
unexpected finalization failures remain in place.

The 26 existing skips relate to missing optional NumPy/OpenCV dependencies and the opt-in host
benchmark. SQLite concurrency was exercised against temporary file databases;
PostgreSQL concurrency and physical cabinet/mobile-device behavior were not run.
The WebSocket registry remains the existing single-worker deployment architecture;
multiple workers would require the existing documented Redis relay work.

## Physical cabinet checks (not executed)

1. Use an isolated test cabinet/database and two funded test customers. Verify Backend,
   Pi and Flutter contain these changes; ESP32/AI firmware stays unchanged. Check
   device credentials, Backend URL, `MIN_WALLET_BALANCE_TO_UNLOCK=50000`,
   `AUTO_PAY_ON_FINALIZE=true`, catalog whole-VND prices, stock and load-cell/camera
   baseline readiness. Keep the Pi ledger/queue directory persistent and retain logs.
   Use an explicit test database URL: the default SQLite path is working-directory
   relative, and this tree has an unrelated empty root DB file. Do not use production
   data. `backend/entrypoint.sh` runs Alembic automatically; no new migration is needed
   here, so choose a test startup command that does not run live migrations.
2. Test static and dynamic QR with wallets at 0, 49,999, 50,000 and above. Failed cases
   must show Vietnamese structured instructions with no new authorized session,
   UART unlock or token consumption. Missing wallets and genuine unpaid debts must
   reject admission. At 50,000, verify normal camera/load-cell baseline and unlock.
3. Confirm pickups totaling 60,000 against 50,000 VND. Expect a banner showing
   50,000 / 60,000 / 10,000. Return enough products and expect removal. Repeat and
   top up from another device/API: expect immediate warning removal without a cart
   version change. Pending/uncertain Sensor Fusion events must not alter TempCart.
4. Interrupt/reconnect WebSocket; simulate a timed-out send and duplicate/out-of-order
   events. Expect disconnect/reconnect and authoritative snapshots. Suppress deliveries
   while the connection appears healthy: cart/balance/lifecycle should resynchronize
   within the active screen's 15-second polling interval without regressing versions.
5. Close and lock with insufficient funds. Physical closure must work; preserve one
   reconciled unpaid order, failed attempt and inventory sale. The session must remain
   pending checkout and Pi must refuse further admission while awaiting settlement.
6. Restart Backend, Pi and app with their test database/ledger/outbox retained. Recover
   that same order. Top up from another device; within the order screen's five-second
   refresh the balance/payment button must update. Retry with a new attempt key;
   disconnect HTTP after commit and resend the identical request/key. Double-tap too.
   Verify one order/purchase debit, nonnegative wallet, paid/completed state and current
   cabinet-authenticated GET SESSION_FINAL `COMPLETED`. Pi must persist that ACK and
   release its gate only after closed/locked checks. Repeat after settlement and a Pi
   restart to validate its already-settled durable recovery.
7. Scan with the second eligible customer. Require a fresh/recovered valid baseline
   for that new session and a real UART UNLOCK acknowledgment. Verify no prior order,
   deduction, reconciliation or cart evidence is repeated.
8. In an isolated legacy-protocol simulation, send `empty_cart: true` after a confirmed
   12,000 VND pickup and a test wallet reduced through normal ledger spending to 100
   after authorized entry. Expect pending checkout and no completion/debit. Return all
   products in a separate clean session and verify legitimate empty closure completes.
9. In a controlled test fixture, reproduce an inventory processing failure before order
   creation. Expect HTTP 202 `RETRYABLE_FAILURE`, no financial effects and the same final
   outbox retry. Correct inventory through existing admin tools; expect one successful
   finalization. A REVIEW_REQUIRED case must remain blocked with no auto/retry charge.
10. Inspect a legacy debt fixture. Normal completed unpaid orders remain payable;
    inconsistent closed session states require the admin repair API and matching
    physical/cart evidence. Check its actor/reason audit, no charge during repair and
    subsequent same-order settlement. Do not bypass review or edit financial records.
11. Attempt fractional product create/update (e.g. 12,000.50): expect 422 and unchanged
    existing data. A legacy fractional catalog row must report `FRACTIONAL_VND_PRICE`;
    confirmed pickup/pricing must reject it instead of truncating. Operator review is
    required for existing fractional cart/financial records.
12. Record session/order/attempt/ledger IDs, authoritative versions, final ACK, Pi gate
    and ESP32 door/lock logs. Physical acceptance remains pending until these checks,
    including camera preprocessing/dependencies and real mobile secure storage, pass.

## Modified files

Pre-existing local database, OS metadata and firmware changes are excluded below.

### Configuration and documentation

- `.env.example`
- `docs/WALLET_BALANCE_GUARD_REALTIME.md`

### Backend implementation

- `backend/app/api/error_handlers.py`
- `backend/app/api/v1/endpoints/device_events.py`
- `backend/app/api/v1/endpoints/payments.py`
- `backend/app/api/v1/endpoints/session_cart_realtime.py`
- `backend/app/api/v1/endpoints/sessions.py`
- `backend/app/core/config.py`
- `backend/app/core/exceptions.py`
- `backend/app/repositories/order_repository.py`
- `backend/app/repositories/wallet_repository.py`
- `backend/app/schemas/session_balance.py`
- `backend/app/schemas/payment.py`
- `backend/app/schemas/product.py`
- `backend/app/services/cart_inventory_service.py`
- `backend/app/services/device_event_service.py`
- `backend/app/services/payment_service.py`
- `backend/app/services/session_balance_service.py`
- `backend/app/services/session_cart_service.py`
- `backend/app/services/session_cart_realtime.py`
- `backend/app/services/session_finalization_service.py`
- `backend/app/services/session_lifecycle_service.py`
- `backend/app/services/shopping_session_service.py`
- `backend/app/services/transaction_lock.py`
- `backend/app/services/unlock_guard_service.py`
- `backend/app/services/wallet_service.py`

### Backend tests

- `backend/tests/conftest.py`
- `backend/tests/test_api_authorization.py`
- `backend/tests/test_device_events_sessions.py`
- `backend/tests/test_finalize_cart_e2e.py`
- `backend/tests/test_loadcell_flow.py`
- `backend/tests/test_orders_payments.py`
- `backend/tests/test_pi_gateway_durable_queue.py`
- `backend/tests/test_qr_access_sessions.py`
- `backend/tests/test_redis_live_cache.py`
- `backend/tests/test_session_finalization.py`
- `backend/tests/test_session_lifecycle_realtime.py`
- `backend/tests/test_static_qr_flow.py`
- `backend/tests/test_wallet_balance_guard.py`
- `backend/tests/test_wallet_balance_recovery.py`
- `backend/tests/test_wallet_audit_regressions.py`
- `backend/tests/wallet_test_helpers.py`

### Pi Gateway

- `edge/pi_gateway/backend_client.py`
- `edge/pi_gateway/tests/test_checkout.py`

### Flutter implementation

- `mobile/lib/core/errors/api_error_parser.dart`
- `mobile/lib/core/storage/token_storage.dart`
- `mobile/lib/features/orders/presentation/providers/order_provider.dart`
- `mobile/lib/features/orders/presentation/screens/order_detail_screen.dart`
- `mobile/lib/features/sessions/data/models/session_balance_model.dart`
- `mobile/lib/features/sessions/data/repositories/session_repository.dart`
- `mobile/lib/features/sessions/data/services/session_cart_realtime_service.dart`
- `mobile/lib/features/sessions/presentation/providers/session_provider.dart`
- `mobile/lib/features/sessions/presentation/screens/session_active_screen.dart`
- `mobile/lib/features/sessions/presentation/widgets/session_balance_banner.dart`

### Flutter tests

- `mobile/test/payment_retry_test.dart`
- `mobile/test/session_balance_test.dart`
- `mobile/test/session_cart_live_test.dart`
- `mobile/test/session_lifecycle_test.dart`
- `mobile/test/wallet_audit_regressions_test.dart`
