# Adaptive tie-break for interaction retry voting

Hardware log 2026-10-05 16:35:32–16:36:10: Milo PICKUP was confirmed and
the reference became Milo=1, Pepsi=2. The next -328g event was rejected with
`unstable_counts:milo_180ml`, so there was no confirmed Pepsi interaction to
broadcast. Later returns compared against the held reference and also failed.
This is an upstream vision/fusion rejection, not evidence of a Flutter/WS failure.
The cropped log does not contain the individual retry frames; actual camera
visibility still needs hardware verification.

The default adaptive retry requests two frames. Two different counts give a
1–1 tie, invalidating the full snapshot even when the other SKU is stable.
Only for a two-frame `interaction_retry` with differing counts, the same
persistent worker now captures and infers exactly one additional fresh frame.
The result requires a strict 2-of-3 count majority for **every** SKU. A missing
third frame or three different counts remains invalid. Unknown labels cannot be
voted away. The result still passes the existing SensorFusion confidence, SKU,
shelf, direction, aggregate mass/tolerance, quantity and idempotency checks.

Example after the confirmed Milo pickup:

```text
before:          Milo=1 Pepsi=2
retry frame 1:   Milo=0 Pepsi=1
retry frame 2:   Milo=1 Pepsi=1
tie-break:       Milo=1 Pepsi=1
voted:          Milo=1 Pepsi=1
delta:          -328g; Pepsi calibrated 335g +/-20g -> CONFIRMED Pepsi x1
```

No unrelated count is ignored, no weight-only SKU guess is made and no reference
is overwritten from an unresolved snapshot. If the majority instead says
Milo=0 Pepsi=1, the full Milo+Pepsi mass check still fails; this patch cannot fix
persistent occlusion/model false negatives by fabricating evidence.

Normal one-frame interactions, matching two-frame retries, three-frame baseline
and final capture remain unchanged. No continuous inference, new model instance,
environment variable, backend API, migration or Flutter contract is introduced.
The failed path adds at most one model invocation; the normal path adds none.
Existing pending-job recovery re-runs the same bounded retry on restart; the final
three-frame evidence is stored through existing inventory/candidate/ledger JSON.

After deploying/restarting between sessions, expected logs for a tie case:

```text
INTERACTION_VOTE_TIEBREAK shelf=shelf_1 unstable_skus=['milo_180ml'] frames=2->3 ...
INVENTORY_VOTE_RESULT shelf=shelf_1 purpose=interaction_retry ... voted=... valid=True
INFERENCE_TIMING shelf=shelf_1 purpose=interaction_retry ... frames=3 requested_frames=2
FUSION status=CONFIRMED ... items={'pepsi_can_330ml': 1}
TEMP_CART_LOCAL_UPDATED ... action=PICKUP sku=pepsi_can_330ml ...
WS_CART_BROADCAST ... quantity=2
```

Tests exercise Milo pickup, -328g Pepsi with fluctuating Milo counts, +190g Milo
return and +326g Pepsi return; immediate backend/WS snapshots before door close;
multi-item pickup/return, low confidence, incompatible mass, unavailable third
frame, unknown labels, restart/duplicates and one persistent serialized worker
across both shelves. Real Pi images, model inference latency and LAN/UI timing
must still be checked on hardware.
