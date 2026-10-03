# Multi-item interaction bundles

One stable shelf weight transition is one atomic interaction bundle. The
single persistent Edge Impulse worker, latest-frame camera capture, fit-longest
preprocessing, dynamic backend-validated baseline, and `ACTIVE_SHELVES` behavior
are unchanged. No inference runs continuously or on an unaffected shelf.

## Configuration

Gateway defaults:

```ini
VISION_BURST_FRAMES=1
VISION_BASELINE_FRAMES=3
VISION_FINAL_FRAMES=3
VISION_INTERACTION_RETRY_ENABLED=true
VISION_INTERACTION_RETRY_FRAMES=2
MAX_INTERACTION_BUNDLE_ITEMS=4
```

Set `MAX_INTERACTION_BUNDLE_ITEMS=4` on the backend too. The bound is the total
number of physical units, not the number of distinct SKUs; accepted configured
bounds are 1..32. Backend quantities must be integers (not booleans, strings,
or fractional numbers), positive, and within this bound. Retry frame counts
are limited to 2..8. Disabling retry still requires the full fusion checks and
turns rejected evidence into an immediate unresolved event.

## Shopping algorithm

1. A stable `WeightEvent` queues one fresh inference frame for its own shelf.
2. Compare the new inventory with the previous observed inventory. Preserve
   every directional SKU count change and every opposite-direction change.
3. Reject mixed pickup/return differences, unknown products, invalid quantities,
   oversized bundles, low/non-finite confidence, shelf conflicts, direction
   conflicts, event-identity conflicts, and time-window violations. A return to
   the wrong shelf retains `WRONG_SHELF` placement evidence.
4. Use the minimum changed-SKU confidence. A pickup that removes the last unit
   can use its previously observed confidence when no current detection remains.
5. Compute `expected = Σ(calibrated_mean_or_unit_weight × quantity)` and
   `tolerance = Σ(existing_calibrated_product_tolerance × quantity)`. The existing
   standard-deviation and calibration min/max rules are preserved. Confirm only
   when `abs(abs(delta) - expected) <= tolerance`.
6. A first-frame aggregate weight mismatch tries unique CPU-only quantity
   completion before spending additional inference frames. If the first frame
   remains rejected, queue one adaptive retry on the same worker.
   The default two fresh frames must agree on every SKU count. Compare the retry
   against the original previous inventory, not the rejected first-frame result.
   Successful interactions never request these additional frames.
7. Only `aggregate_weight_mismatch` can enter CPU-only quantity
   completion. Changed SKUs remain mandatory visual identity evidence, and
   their observed quantities become lower bounds. Search the same-SKU quantities
   first, then rule out competing shelf-configured multi-SKU completions.
   Pickups are bounded by previous observed stock; returns by the live local
   TempCart. Total units remain within `MAX_INTERACTION_BUNDLE_ITEMS`. Exactly
   one complete calibrated-weight solution is required; zero/multiple solutions,
   missing identity, low confidence, and mixed directions remain unresolved.
   This stage requests no additional inference. Searches stop at two solutions
   or 10,000 visited nodes; exhausted searches can never confirm an interaction.
8. A confirmed bundle emits one `FusionResult` per SKU, carrying its quantity.
   Children have deterministic UUIDs derived from the weight event, candidate,
   and SKU, and share an `interaction_group_id`. Commit all children atomically
   to the ledger before cart mutation or HTTP enqueue.
9. Apply all quantities before the controller forces a single complete cart
   snapshot and wakes background HTTP sync. An underflowing return rejects the
   entire bundle, leaves existing items untouched, and requires review.

For configured calibrated weights of Milo 190g and Pepsi 335g, Milo x1 + Pepsi
x1 expects 525g and Pepsi x2 expects 670g. If their calibrated tolerances are
12g and 20g, the respective aggregate tolerances are 32g and 40g. No catalog
calibration values are changed by quantity completion. Use the actual product
calibration metadata when checking hardware logs.

## Event contract and backend delivery

The existing `product_interaction` route remains in use. `FusionResult` adds
`quantity=1` and `interaction_group_id=None` defaults. Older events remain
single-unit events; the legacy motion-tracking single-result fusion API remains
available. Inventory candidates use bundle fusion through the ingest APIs.

Every child includes evidence containing:

- parent `weight_event_id` and `vision_candidate_id`;
- `interaction_group_id` and complete `bundle_items` map;
- `actual_aggregate_delta_g`, `expected_aggregate_weight_g`, `aggregate_tolerance_g`;
- `previous_counts`, `current_counts`, and nested frame/confidence evidence.

Quantity-completed children additionally carry
`recovery_mode="weight_guided_quantity_completion"`, `observed_bundle_items`,
`recovered_bundle_items`, and `candidate_solution_count`. A count of two means
at least two solutions (`candidate_solution_count_capped=true`); an incomplete
CPU search is marked `recovery_search_exhausted=true` and stays unresolved.
Confidence still represents the observed visual identity, not a fabricated
detection for a weight-completed SKU. Camera counts are retained unchanged as
evidence and current observed inventory. Persistent occlusion in subsequent
interactions may still require final reconciliation/review.

For the observed Milo return: visual change x1 plus +365g, with cart quantity
two, uniquely yields x2 (380g +/-24g). The existing reducer removes both units
atomically and the normal realtime snapshot/sync path runs immediately. If the
cart changes before commit, the existing whole-bundle underflow check still
rejects the return without a partial mutation.

Children continue to send SKU/evidence, not authoritative prices. The backend
validates quantities and resolves cabinet membership, product metadata, and
prices. For multiple SKUs, it persists earlier children without changing the
SessionCart, then applies the complete group in the last child's transaction.
Only a complete group broadcasts `temp_cart.updated`; no intentionally partial
cart is shown. Existing correlation/idempotency checks prevent replay mutation.
Pending backend groups are reconstructed from existing persisted DeviceEvents.

A later product event, cart snapshot, or checkout request cannot overtake an
earlier unacknowledged commerce event in the same session, including retry-delayed,
quarantined, and exhausted requests. Other sessions remain independent. P0
commerce uses a dedicated HTTP worker; P1 fallback snapshots and P2 telemetry
use a separate worker and cannot delay a new P0 request behind slow HTTP.
Matching snapshots do not rebroadcast an event-owned cart; conflicting snapshots
are rejected rather than overwriting confirmed movements. See
[Realtime latency](realtime-cart-latency.md) for priorities and retry behavior.
Snapshots also wait until all confirmed children have durable outbox ownership.
An exhausted child intentionally blocks automatic progression until delivery
is repaired; it is not silently skipped.

Flutter uses the unchanged backend-priced snapshot contract. Multi-unit and
multi-SKU quantities replace the visible cart atomically, including duplicate
snapshots; REST remains fallback. No Flutter price or interaction-delta logic
is added.

## Recovery and final reconciliation

No database migration is needed. Quantity/group metadata lives in the ledger's
existing evidence JSON, with default-one decoding for legacy rows. Pending
weights, original previous inventory, retry phase, and accepted-but-not-yet-
committed inventory evidence live in existing session vision-state JSON.
Recovery requeues an interrupted inference/retry or reuses accepted durable
evidence, restores independent weight evidence, and skips already committed
parent IDs. A crash between ledger commit and HTTP enqueue replays every child
quantity once and resumes pending delivery.
Quantity completion is reproducible from the persisted original previous/current
inventory, weight, retry phase, current calibration, and ledger-rebuilt cart;
accepted images are reused without another model invocation. Candidate/group/
child IDs are unchanged by completion, preserving parent idempotency.

Final reconciliation counts confirmed quantities, not event rows. Missing
movements can be recovered only using final inventory plus unused unresolved
aggregate weight evidence: enumerate bounded subsets of the missing final
quantities and accept exactly one compatible combination. Stop at two solutions
and leave competing combinations unresolved. Require usable final/baseline SKU
confidence and preserve shelf/weight checks. Never reuse weight belonging to
an already confirmed parent. Resolution links are committed atomically with
all correction children; replay cannot add their quantities twice. Mixed
directions remain review-required rather than being inferred from a net weight.

Rapid overlapping transitions on the same shelf may erase an intermediate
physical inventory before inference sees it. Ambiguous evidence is kept for
final reconciliation/review; it is not split into guessed shopping bundles.

## Hardware validation

Trace `INTERACTION_BUNDLE_DETECTED`, `BUNDLE_WEIGHT_CHECK`,
`INTERACTION_RETRY_SUBMITTED`, `FUSION_BUNDLE_CONFIRMED`,
`TEMP_CART_BUNDLE_UPDATED`, and existing inference/cart timing and sync logs.
`WEIGHT_GUIDED_BUNDLE_RECOVERY` reports parent event, shelf, action, observed and
recovered bundles, actual/expected aggregate mass, tolerance, and solution count.
On the Pi, verify simultaneous same-SKU and mixed-SKU pickups/returns, load-cell
settling with aggregate masses, hand occlusion triggering retry, and minimum
confidence across products. Verify normal successes still log one inference
frame, retries use fresh frames, and network/power interruptions recover without
partial carts or duplicate units. The roughly 610–660ms hardware measurement
provided for single-frame interactions has not been re-measured here.

## Changed files

The shopping-time quantity recovery changes only:

- `edge/pi_gateway/sensor_fusion.py`: bounded completion and recovery evidence/logs;
- `edge/pi_gateway/shelf_vision.py`: post-retry hook and live-cart quantity provider;
- `edge/pi_gateway/app.py`: wire the provider to the ledger-rebuilt live cart;
- `edge/pi_gateway/tests/test_weight_guided_recovery.py`: recovery safety/restart tests;
- `edge/pi_gateway/tests/test_interaction_bundles.py`: cart-bound harness, realtime
  recovered snapshot coverage, and a truly unmatchable retry-exhaustion fixture;
- `docs/interaction-bundles.md` and `docs/two-shelf-vision-architecture.md`.

No new environment variables, API endpoints, migrations, backend implementation,
Flutter implementation, model instances, or inference frames are introduced.
The original bundle implementation touched the following files:

Backend:

- `.env.example`
- `backend/app/core/config.py`
- `backend/app/services/session_cart_service.py`
- `backend/app/services/device_event_service.py`
- `backend/app/api/v1/endpoints/device_events.py`
- `backend/tests/test_product_interaction_bundles.py`

Gateway:

- `edge/pi_gateway/.env.example`
- `edge/pi_gateway/config.py`
- `edge/pi_gateway/app.py`
- `edge/pi_gateway/models.py`
- `edge/pi_gateway/shelf_vision.py`
- `edge/pi_gateway/sensor_fusion.py`
- `edge/pi_gateway/temp_cart.py`
- `edge/pi_gateway/edge_event_processor.py`
- `edge/pi_gateway/event_ledger.py`
- `edge/pi_gateway/final_reconciliation.py`
- `edge/pi_gateway/session_controller.py`
- `edge/pi_gateway/telemetry_service.py`
- `edge/pi_gateway/backend_client.py`
- `edge/pi_gateway/durable_queue.py`
- `edge/pi_gateway/tests/test_interaction_bundles.py`
- `edge/pi_gateway/tests/test_live_shopping_path.py`

Flutter/docs:

- `mobile/test/session_cart_live_test.dart`
- `docs/two-shelf-vision-architecture.md`
- `docs/interaction-bundles.md`

Existing unrelated worktree changes are not part of this implementation.

## Validation

- Complete Python suite: 458 passed (`.venv313/bin/python -m pytest -q`).
- Complete Flutter suite: 17 passed (`flutter test` from `mobile/`).
- `git diff --check`: passed.
- Tests cover quantity defaults/validation, multi-unit and multi-SKU pickup and
  return, aggregate tolerances, conservative confidence, mixed directions,
  adaptive fresh-frame voting, complete-cart snapshots/WebSocket/UI updates,
  atomic underflow and ledger rollback, network ordering/replay, interrupted
  retry/candidate recovery, final quantities and unique/ambiguous reconciliation,
  order/stock idempotency, and serialized two-shelf single-model inference.
- Quantity recovery adds 27 cases (including the existing controller test's
  recovered-bundle variant): occluded Milo x2 pickup/return, normal x1, no match,
  overlapping quantity/bundle tolerances, stock/cart bounds, unique multi-SKU
  pickup/return, confidence/identity/direction requirements, calibration rules,
  CPU search exhaustion, atomic underflow recheck, realtime snapshot/wakeup,
  restart during retry or before ledger commit, and duplicate ledger replay.

Camera/load-cell/EIM hardware timing, physical occlusion, real Pi power-loss
recovery, and simultaneous hardware shelf transitions remain to be tested on
the cabinet. Existing test startup also writes to the already-dirty demo SQLite
database; that file was not reverted or reset.
