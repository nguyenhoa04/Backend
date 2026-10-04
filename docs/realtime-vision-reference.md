# Confirmed inventory reference and realtime sequential-event catch-up

## Defect verified from hardware logs

The 2026-10-04 log showed shelf_2's previous inventory as all zeros, followed
by a frame containing Milo, Pocky and TH. The old coordinator advanced its
inventory reference whenever inference was `valid=True`, even when fusion
rejected the interaction. A successful inference is not a confirmed inventory
movement: an occluded zero-count frame could poison the next comparison,
causing products becoming visible again to be interpreted as multi-item returns.

Weight-guided quantity recovery had a related issue: confirmed quantities could
exceed the visible count change, but the reference still used raw camera counts.
The next pickup then included an already-accounted product and mismatched weight.

## Corrected ordering

1. Capture/vote and assess the interaction using the last confirmed reference.
2. Commit the normal fusion result through `EdgeEventProcessor` / `EventLedger`.
3. For a recent sequential mismatch, try the existing reconciliation validator
   against that shelf's baseline, the new inventory and real ledger weight evidence.
4. Accept catch-up only when every remaining inventory delta is explained by
   CONFIRMED corrections; reject partial, ambiguous, low-confidence or invalid
   evidence. Existing calibrated tolerances, shelf mapping and bundle limits apply.
5. Commit corrections through the same durable processor/outbox. Resolution links
   clear only the unresolved events that those confirmed corrections actually prove.
6. ACK derives the inventory reference from baseline plus ledger-confirmed quantities,
   not the raw image. Force the existing snapshot and wake asynchronous delivery.

Same-shelf queued candidates wait for the previous ledger ACK; different shelves
still use one serialized model. No new model, continuous inference, detector tuning,
environment variable, database migration or WebSocket contract is introduced.

Example: two stable weight events -190g and -335g, but both bursts already see
Milo 2->1 / Pepsi 2->1. Individual comparison can fail because each image includes
both actions. Realtime catch-up can resolve the two real weights uniquely into
Milo x1 + Pepsi x1 while the door remains open. No price is calculated on the Pi.

Only unresolved evidence within the existing fusion window is eligible for
realtime catch-up. Unexplained physical events remain unresolved, even if other
inventory differences are corrected. Opposing/mixed moves without adequate
evidence are not guessed. Final reconciliation and checkout blocking remain active.

## Restart and logs

On recovery, rebuild the current reference from the immutable session baseline
and confirmed ledger movements. This repairs legacy zero-count references and
the crash between commerce commit and ACK without recapturing baseline. Pending
durable images can finish catch-up after an unresolved commit; idempotent IDs
prevent duplicate product delivery. Negative/contradictory ledger-derived stock
fails recovery explicitly instead of being silently clamped.

Useful logs:

```text
VISION_REFERENCE_HELD event=... shelf=shelf_2 reason=unresolved counts=...
VISION_REFERENCE_UPDATED event=... shelf=... observed=... accounted=...
VISION_REFERENCE_RECOVERED session=... shelf=... observed=... accounted=...
INTERACTION_RECONCILIATION_READY session=... shelf=... corrections=...
INTERACTION_RECONCILIATION_COMMITTED session=... results=...
TEMP_CART_LOCAL_UPDATED ...
TEMP_CART_SYNC_QUEUED ...
```

## The 75g return is still conflicting physical evidence

The supplied frame proposed Milo x1 + Pocky x1 + TH x1, whose current calibration
totals `190 + 48 + 113 = 351g`, not the measured +75g. Even a single Pocky return
(48g, tolerance 7g) would not fit +75g. Do not widen calibration tolerances,
discard unresolved ledger entries, reset/tare the loadcell mid-session or force
confirmation to hide this conflict. Review the complete weight samples, physical
actions, hand pressure/settling, baseline and earlier five unresolved events.

Hardware checks after deploying between sessions:

- Milo pickup, then Pepsi pickup, then Pepsi return: cart must end with Milo x1.
- Repeat while the first inference is in flight; compatible evidence must catch up
  without waiting for door close.
- Cover/uncover the shelf camera: rejected zero frames must not become the reference.
- Confirm actual deltas around 190g, 335g, 48g, 52g and 113g as appropriate; the
  existing weight/vision validation still rejects real mismatches.
- Restart during pending evidence/ACK; ledger replay must not double-add items.
- Unexplained physical events must still block automatic checkout.

Regression tests use the current canonical two-shelf layout/calibration, not a
new demo inventory, and verify raw-only evidence never mutates the cart.
