# Multi-SKU visual overcount recovery

Hardware log 2026-10-05 16:56:13–16:56:16:

```text
confirmed reference: Milo=2 Pepsi=2
physical weight:     1031 -> 518g, delta=-513g
camera/retry vote:   Milo=1 Pepsi=0
raw pickup:         Milo x1 Pepsi x2 -> expected 860g +/-52g
old result:         UNRESOLVED aggregate_weight_mismatch -> no UI update
```

The count vote was stable but wrong: the remaining Pepsi was not detected.
A third voting frame cannot repair a persistent false negative. The existing
quantity solver treated every observed removal as a mandatory lower bound and
could increase quantities but could not reduce the apparent Pepsi x2.

The solver now has a bounded `weight_guided_visual_overcount_correction` path.
It runs on an otherwise valid, sufficiently confident multi-SKU candidate whose
raw expected mass is strictly greater than measured mass plus the existing
tolerance. At least one observed SKU must still be visible with sufficient
confidence; all-zero images are excluded. Previous inventory confidence must
support every observed SKU. Raw before/after counts must agree with the claimed
directional changes. Mixed directions, wrong shelf, invalid frames, single-SKU
quantity guesses and isolated historical unresolved discrepancies cannot enter.

Every visually changed SKU remains mandatory with quantity >=1. No identity is
discarded because another SKU is nearer in mass. Observed-SKU upper bounds are
their apparent count changes, further limited by confirmed stock for pickup or
confirmed local cart for return. All other possible shelf quantities are still
searched to detect competing completions. CPU/unit limits, weight calibration,
tolerances and confidence rules are unchanged. Exactly one complete solution is
required; zero/multiple solutions remain unresolved and cannot mutate the cart.

For -513g the unique solution is Milo x1 + Pepsi x1: expected525g +/-32g.
Milo x1 + Pepsi x2 remains incompatible. The raw image counts are preserved in
evidence, while the reference is rebuilt from baseline plus confirmed ledger
quantities, becoming Milo=1 Pepsi=1. This avoids poisoning the next interaction.
Recovery is attempted before visual retry; the valid one-frame fast path and one
persistent EIM worker remain intact. Confirmation uses the existing atomic local
bundle commit, durable P0 product events and backend `temp_cart.updated` flow.

Expected logs:

```text
VISION_QUANTITY_CORRECTED ... observed={'milo_180ml':1,'pepsi_can_330ml':2} recovered={'milo_180ml':1,'pepsi_can_330ml':1} ... solutions=1
FUSION status=CONFIRMED ... items={'milo_180ml':1,'pepsi_can_330ml':1}
TEMP_CART_LOCAL_UPDATED ... action=PICKUP ...
VISION_REFERENCE_UPDATED ... observed=... accounted={'milo_180ml':1,'pepsi_can_330ml':1}
WS_CART_BROADCAST ... quantity=2
```

Persisted evidence contains original/recovered quantities, lower/upper bounds,
aggregate expected/measured weight, unchanged tolerance and solution count.
Existing ledger/candidate JSON recovery needs no schema migration. A crash before
commit re-evaluates the same bounded proof; a crash after commit rebuilds the
accounted inventory and does not replay the raw count as a second movement.
No backend, Flutter, model labels, payment, baseline or final reconciliation API
changes are introduced. Old unresolved hardware sessions are not rewritten.

Limits: this cannot resolve a weight-only return when the image shows no new SKU
change. The cropped +512g return showed Milo=1 Pepsi=1; if no subsequent clean
frame shows returned products, it must remain unresolved. Do not auto-clear a
cart from return weight alone. Actual Pi camera occlusion/placement, fresh frames
and end-to-end LAN/UI latency still need hardware validation.
