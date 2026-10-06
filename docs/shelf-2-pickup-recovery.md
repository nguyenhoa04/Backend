# Shelf 2 pickup / immediate put-back recovery

## Log diagnosis (2026-10-05)

- Shelf 1 matched backend stock while shelf 2 repeatedly detected TH=0 against
  backend TH=1. Keeping unlock blocked until TH was detected is required.
- During this pre-unlock period, real weight sampling continued, but the old
  controller still fed transitions into fusion without a valid baseline. No
  interaction camera job could exist, so these expired as
  `vision_evidence_missing` and polluted the session's uncertain count.
- After successful baseline and UNLOCK, the -45.5g Nabati pickup image reported
  both Nabati and TH disappearing. Weight does not prove that bundle. The screenshot
  does not show the subsequent retry/fusion result, so it cannot establish whether
  the actual device later recovered; tests reproduce both clean and still-invalid
  retry outcomes.

## Changes

1. Before a valid active-shelf vision baseline, continue real loadcell sampling,
   stability tracking, STATUS and telemetry. Do not submit commerce weight
   evidence or mutate the cart. Log `WEIGHT_EVENT_IGNORED_BEFORE_BASELINE`.
2. Normal valid single-frame shopping interactions retain the fast path. Failed
   evidence still tries the existing weight-guided quantity recovery first.
3. Production gateway delays only the failed visual retry by 500–1000ms, derived
   from existing `WEIGHT_SETTLING_TIME_MS`, then requests the existing fresh
   `VISION_INTERACTION_RETRY_FRAMES` burst (default 2). It never sleeps the UART,
   background HTTP, or persistent EIM worker. Other shelves can use the model
   while one shelf's grace period is pending. There is one retry, not continuous
   inference. Durable pending records retain the deferred state across restart;
   monotonic deadlines are regenerated, not reused after reboot.
4. A rapid pickup/put-back that leaves no usable intermediate product image may
   resolve as **no net change**, but only if both independent consecutive weight
   events are present on the same shelf, within the fusion window, and their
   endpoints/deltas balance within existing shelf stability noise tolerance.
   A fresh high-confidence inventory must exactly match baseline plus all
   confirmed movements. Neither an all-zero occluded image nor weight alone is
   enough when accounted stock is non-zero.
5. No-net proof is an internal `NO_CHANGE` ledger audit, with zero quantity and
   no SKU. It atomically links/resolves the original two unresolved entries.
   It never runs the cart reducer or sends a backend `product_interaction`.
   Restart and duplicate replay preserve the same cart and resolution. Genuine
   unresolved physical evidence still blocks checkout. Final reconciliation uses
   the same proof and respects these durable resolution links.

No model, camera, confidence threshold, SKU weight/tolerance, price, payment,
WebSocket contract, DB schema or environment-variable additions are required.
Backend demo stock was already changed locally to TH=1; the old test fixture
expecting TH=2 was updated without reverting that catalog change. Static Pi
`initial_quantities` remain seed/reference data, not an unlock condition.

## Expected test / hardware logs

Start a new session after deploying the gateway; do not delete an old session's
ledger or silently clear real unresolved events.

```text
BASELINE_INVENTORY_MISMATCH ... shelf=shelf_2 ... detected count differs from backend stock
WEIGHT_EVENT_IGNORED_BEFORE_BASELINE ...
BASELINE_INVENTORY_MATCH ... shelf=shelf_2 ...
UART -> ESP32 | UNLOCK
INTERACTION_BURST_SUBMITTED ... shelf=shelf_2 ...
INTERACTION_RETRY_DEFERRED ... delay_ms=500 ...   # only if evidence fails
INTERACTION_RETRY_CAPTURE_STARTED ... frames=2
FUSION status=CONFIRMED ... nabati_cheese_50g ...
TEMP_CART_LOCAL_UPDATED ... action=PICKUP ... quantity=1
WS_CART_BROADCAST ... quantity=1
TEMP_CART_LOCAL_UPDATED ... action=RETURN ... quantity=0
WS_CART_BROADCAST ... quantity=0
```

For an unobservable fast pickup/put-back with proven no net change, expect
`INTERACTION_NO_NET_CHANGE_RESOLVED` and `VISION_REFERENCE_UNCHANGED`, no fabricated
pickup/return delivery, and no Nabati in the final temporary cart. Camera occlusion
can still exceed the bounded retry; mismatching mass, low confidence, stale
frames, weight discontinuity or a non-restored inventory must remain unresolved.

Tests cover baseline sampling without commerce contamination, occluded Nabati
pickup/return, independent shelf scheduling, bounded/recovered retries, no-net
durability/idempotency and negative proof cases, and real backend/WebSocket cart
updates before door close. Raspberry Pi camera visibility, hand occlusion,
calibration and actual LAN end-to-end latency still require hardware verification.
