# Shelf 2 return calibration and independent interactions

## Hardware log, 2026-10-04 16:00

The camera correctly observed Nabati increasing from 0 to 1. Its stable return
weight was +64g. The canonical Pi fallback catalog still specifies Nabati 52g
with 7g tolerance: 64g is outside 45–59g. Consequently fusion correctly rejected
that return as `aggregate_weight_mismatch`.

The confirmed inventory reference remained Nabati=0. The later TH pickup showed
TH decreasing and the previously returned Nabati still present. Those were
misclassified as one `mixed_direction_bundle`. In addition, the later TH delta
was -130g, outside the fallback TH calibration of 113g with 10g tolerance.

This is not a WebSocket delivery failure. An unconfirmed interaction cannot
remove an item from either the local or backend cart.

## Changes

- The gateway requests `include_weight_calibration=true` on the existing
  authenticated `GET /api/v1/device/inventory` request for active shelf SKUs.
  The default API response is unchanged. Opt-in items add `weight_calibration`
  containing current Product unit weight, tolerance, mean, standard deviation,
  min/max and sample count; price is not sent or changed.
- Only a matching, valid session baseline can install backend calibration into
  the shared Pi catalog. Fusion, weight-guided quantity recovery and final
  reconciliation therefore use the same metadata. Invalid metadata blocks unlock
  and does not partially update the catalog.
- Supplied calibration is frozen in baseline JSON in the existing durable ledger
  and restored before recovered interactions. No migration, new environment
  variable, or additional inference/HTTP worker is required. Existing sessions
  without this field keep their backward-compatible fallback behavior.
- A disjoint new SKU may be processed independently of an unchanged old
  unresolved discrepancy. This requires a durable, high-confidence prior image,
  a matching current image for the disputed SKU, a clean inventory reference for
  each newly moving SKU, and continuous independent stable weight samples.
  Real mixed movements, changes to the disputed SKU, missing weight continuity,
  low confidence and mismatching mass still fail closed.
- Quantity recovery and final reconciliation cannot borrow the isolated old
  SKU's cart quantity or missing inventory to explain a new event's weight.
- The old unresolved event is **not** removed, retried as commerce, or marked
  confirmed merely because a different product was subsequently handled.
  Automatic checkout remains blocked while that physical evidence is unresolved.

## Calibration required on hardware

Do not blindly change defaults to 64g and 130g based on one screenshot. Measure
at least 20 settled pickup/return cycles per SKU, on the actual shelf, without
hand pressure, friction, re-tare or loadcell scaling changes during the session.
Use the existing admin Product UI/API to record the verified mean, tolerance,
standard deviation, min/max and sample count. If pickup/return measurements differ
systematically, diagnose the loadcell/mechanics rather than widening tolerance.
See [sensor_fusion_architecture.md](sensor_fusion_architecture.md#weight-calibration).

Deploy **backend and Pi gateway**, then test with a new valid baseline/session.
An already active session intentionally keeps its original calibration; do not
delete its ledger or reset its baseline during shopping. Older backend versions
without calibration metadata remain supported via the Pi fallback catalog, but
cannot fix the calibration mismatch in this log.

Expected logs with verified calibration:

```text
BASELINE_INVENTORY_MATCH ...
PRODUCT_CALIBRATION_APPLIED ... shelf=shelf_2 sku=nabati_cheese_50g expected_g=... tolerance_g=... samples=...
INTERACTION_BURST_RESULT ... previous=... current=...
BUNDLE_WEIGHT_CHECK ... shelf=shelf_2 action=RETURN items={'nabati_cheese_50g': 1} actual_g=... expected_g=... tolerance_g=... matched=true
FUSION status=CONFIRMED ...
TEMP_CART_LOCAL_UPDATED ... action=RETURN sku=nabati_cheese_50g ...
VISION_REFERENCE_UPDATED ...
WS_CART_BROADCAST ...
```

If a prior unrelated mismatch remains, expect
`INTERACTION_PRIOR_UNRESOLVED_ISOLATED` before fusion for the new interaction;
the old uncertain count and checkout protection must remain. On restart, expect
`PRODUCT_CALIBRATION_RESTORED` with the session's frozen values.

Regression coverage includes opt-in API/authentication, metadata delivery,
invalid calibration atomicity, session freezing/recovery, calibrated Nabati/TH
pickup/return, persistent historical discrepancy isolation, occluded frames,
genuine weight/mixed-direction conflicts, duplicate protection and actual
backend `temp_cart.updated` broadcasts without door close.
