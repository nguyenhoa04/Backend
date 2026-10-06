from dataclasses import replace

import pytest

from edge_event_processor import EdgeEventProcessor
from final_reconciliation import FinalInventoryReconciler
from models import EventAction, FusionStatus
from product_catalog import ProductCatalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from edge.pi_gateway.tests.test_interaction_bundles import DeferredWorker, Harness, MILO, NABATI, PEPSI, POCKY, inventory


TH = "th_true_milk_110ml"


def retry(h, delta, counts, *, shelf="shelf_2", confidences=None):
    weight = h.submit(delta, shelf=shelf)
    # Missing identity still requires visual retry; uniquely recoverable counts
    # now complete on the first frame, before requesting additional inference.
    assert h.complete(dict(h.vision.state.current[shelf].counts)) == []
    assert h.worker.jobs[-1][1:3] == ("interaction_retry", 2)
    candidates = h.complete(counts, confidences=confidences)
    assert len(h.worker.jobs) == h.event_index + 1  # Only this event requested retry.
    return weight, candidates


def pickup_two(h):
    h.submit(-366)
    result, = h.commit(h.complete({MILO: 2, PEPSI: 2}))
    assert result.quantity == 2


def test_occluded_milo_return_recovers_two_atomically_before_door_close(tmp_path, caplog):
    caplog.set_level("INFO")
    delivered = []
    h = Harness(tmp_path, sender=lambda session, result: delivered.append(result) or True)
    pickup_two(h)
    weight, candidates = retry(h, 365, {MILO: 3, PEPSI: 2})
    assert h.processor.cart.quantity_of(MILO) == 2  # Solver itself cannot mutate.
    result, = h.commit(candidates)
    assert result.status == FusionStatus.CONFIRMED
    assert result.action == EventAction.RETURN
    assert result.quantity == 2
    assert h.processor.cart.quantity_of(MILO) == 0
    assert h.vision.state.status == "door_open"
    assert delivered[-1].evidence["latency_trace"]["ledger_committed_at_unix_ms"] > 0
    assert replace(delivered[-1], evidence=result.evidence) == result
    assert result.evidence["recovery_mode"] == "weight_guided_quantity_completion"
    assert result.evidence["observed_bundle_items"] == {MILO: 1}
    assert result.evidence["recovered_bundle_items"] == {MILO: 2}
    assert result.evidence["actual_aggregate_delta_g"] == 365
    assert result.evidence["expected_aggregate_weight_g"] == 380
    assert result.evidence["aggregate_tolerance_g"] == 24
    assert result.evidence["candidate_solution_count"] == 1
    assert result.evidence["previous_counts"] == {MILO: 2, PEPSI: 2}
    assert result.evidence["current_counts"] == {MILO: 3, PEPSI: 2}
    assert h.fusion.fuse_bundle(candidates[0], weight) == [result]
    assert h.processor.handle_vision(candidates[0]) == []
    assert h.processor.handle_weight(weight) == []
    for marker in ("WEIGHT_GUIDED_BUNDLE_RECOVERY", "FUSION_BUNDLE_CONFIRMED", "TEMP_CART_BUNDLE_UPDATED"):
        assert marker in caplog.text
    # The final physical count can clear occlusion; confirmed quantities remain
    # authoritative events and cannot be counted a second time by reconciliation.
    assert FinalInventoryReconciler(h.catalog, h.shelves).reconcile(
        session_id="session-1", baseline=h.vision.state.baseline,
        final={"shelf_2": inventory("shelf_2", {MILO: 4, PEPSI: 2})},
        ledger_results=h.processor.session_results(),
    ) == []


def test_occluded_milo_pickup_recovers_two(tmp_path):
    h = Harness(tmp_path)
    _, candidates = retry(h, -366, {MILO: 3, PEPSI: 2})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 2
    assert h.processor.cart.quantity_of(MILO) == 2
    assert result.evidence["observed_bundle_items"] == {MILO: 1}


def test_normal_single_item_keeps_one_frame_and_no_recovery(tmp_path):
    h = Harness(tmp_path)
    h.submit(-190)
    result, = h.commit(h.complete({MILO: 3, PEPSI: 2}))
    assert result.quantity == 1
    assert "recovery_mode" not in result.evidence
    assert len(h.worker.jobs) == 1


@pytest.mark.parametrize("returning", [False, True])
def test_recovery_cannot_exceed_previous_stock_or_local_cart(tmp_path, returning):
    h = Harness(tmp_path, baseline={"shelf_2": {MILO: 1, PEPSI: 0}})
    if returning:
        h.submit(-190)
        h.commit(h.complete({MILO: 0, PEPSI: 0}))
    _, candidates = retry(h, 365 if returning else -366, {MILO: 1 if returning else 0, PEPSI: 0})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["candidate_solution_count"] == 0
    assert h.processor.cart.quantity_of(MILO) == int(returning)


def test_no_matching_quantity_remains_unresolved(tmp_path):
    h = Harness(tmp_path)
    _, candidates = retry(h, -345, {MILO: 3, PEPSI: 2})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["candidate_solution_count"] == 0
    assert h.processor.cart.is_empty()


def test_two_same_sku_quantities_in_tolerance_are_not_guessed(tmp_path):
    h = Harness(tmp_path, baseline={"shelf_2": {MILO: 4, PEPSI: 0}})
    h.fusion.catalog = ProductCatalog([replace(product, tolerance_grams=50) if product.sku == MILO else product
                                      for product in h.catalog.all_products()])
    # x1 fails; both x2 (380 +/-100) and x3 (570 +/-150) match 450g.
    _, candidates = retry(h, -450, {MILO: 3, PEPSI: 0})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["candidate_solution_count"] == 2
    assert result.evidence["candidate_solution_count_capped"]
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize("delta,counts,expected", [
    (-525, {MILO: 3, PEPSI: 2}, {MILO: 1, PEPSI: 1}),
    (-715, {MILO: 3, PEPSI: 1}, {MILO: 2, PEPSI: 1}),
])
def test_unique_multi_sku_completion_preserves_all_visual_lower_bounds(tmp_path, delta, counts, expected):
    h = Harness(tmp_path)
    _, candidates = retry(h, delta, counts)
    results = h.commit(candidates)
    assert {result.sku_id: result.quantity for result in results} == expected
    assert all(result.status == FusionStatus.CONFIRMED for result in results)
    assert len({result.interaction_group_id for result in results}) == 1
    assert h.processor.cart.total_quantity == sum(expected.values())
    assert all(result.evidence["candidate_solution_count"] == 1 for result in results)


def test_unique_multi_sku_return_is_bounded_by_all_cart_quantities(tmp_path):
    h = Harness(tmp_path)
    h.submit(-525)
    h.commit(h.complete({MILO: 3, PEPSI: 1}))
    _, candidates = retry(h, 525, {MILO: 4, PEPSI: 1})
    results = h.commit(candidates)
    assert {result.sku_id: result.quantity for result in results} == {MILO: 1, PEPSI: 1}
    assert all(result.action == EventAction.RETURN for result in results)
    assert h.processor.cart.is_empty()


def test_recovery_uses_current_calibration_mean_and_standard_deviation(tmp_path):
    h = Harness(tmp_path)
    h.fusion.catalog = ProductCatalog([
        replace(product, calibration_mean_g=180, calibration_std_dev_g=8) if product.sku == MILO else product
        for product in h.catalog.all_products()
    ])
    _, candidates = retry(h, -365, {MILO: 3, PEPSI: 2})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 2
    assert result.evidence["expected_aggregate_weight_g"] == 360
    assert result.evidence["aggregate_tolerance_g"] == 48


def test_recovery_total_physical_units_remain_bounded(tmp_path):
    h = Harness(tmp_path, max_items=2)
    _, candidates = retry(h, -570, {MILO: 3, PEPSI: 2})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["candidate_solution_count"] == 0


@pytest.mark.parametrize("fast_path_solution", [False, True])
def test_exhausted_cpu_search_cannot_confirm_a_partial_search(tmp_path, fast_path_solution):
    skus = (MILO, PEPSI, TH, POCKY, NABATI)
    h = Harness(tmp_path, baseline={"shelf_1": {sku: 32 for sku in skus}}, max_items=32)
    shelf = replace(h.shelves.shelves["shelf_1"], expected_skus=skus)
    h.fusion.shelves = replace(h.shelves, shelves={"shelf_1": shelf})
    if fast_path_solution:
        h.fusion.catalog = ProductCatalog([
            replace(product, calibration_mean_g=500_000) if product.sku == MILO else product
            for product in h.catalog.all_products()
        ])
    _, candidates = retry(h, -1_000_000, {sku: 31 if sku == MILO else 32 for sku in skus}, shelf="shelf_1")
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["recovery_search_exhausted"]
    assert result.evidence["candidate_solution_count"] == int(fast_path_solution)
    assert result.evidence["recovered_bundle_items"] == {}
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize("delta", [-213, -226])
def test_competing_multi_sku_bundles_including_same_sku_solution_are_unresolved(tmp_path, delta):
    h = Harness(tmp_path, baseline={"shelf_1": {TH: 3, POCKY: 3, NABATI: 3}})
    # TH identity is certain; TH+2 Pocky and TH+2 Nabati both fit. At 226g
    # even TH x2 fits: the preferred fast path must not hide other solutions.
    _, candidates = retry(h, delta, {TH: 2, POCKY: 3, NABATI: 3}, shelf="shelf_1")
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["candidate_solution_count"] == 2
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize("counts,confidences,reason", [
    ({MILO: 4, PEPSI: 2}, None, "no_usable_count_changes"),
    ({MILO: 3, PEPSI: 3}, None, "mixed_direction_bundle"),
    ({MILO: 3, PEPSI: 2}, {MILO: .5, PEPSI: .95}, "vision_confidence_below_threshold"),
])
def test_no_identity_mixed_or_low_confidence_never_use_quantity_recovery(tmp_path, counts, confidences, reason):
    h = Harness(tmp_path)
    _, candidates = retry(h, -366, counts, confidences=confidences)
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == reason
    assert "recovery_mode" not in result.evidence
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize("during_retry", [True, False])
@pytest.mark.parametrize("returning", [True, False])
def test_restart_reuses_recovery_evidence_and_ledger_replay_never_duplicates(tmp_path, during_retry, returning):
    h = Harness(tmp_path)
    if returning:
        pickup_two(h)
    weight = h.submit(365 if returning else -366)
    counts = {MILO: 3, PEPSI: 2}
    assert h.complete(dict(h.vision.state.current["shelf_2"].counts)) == []
    if not during_retry:
        candidate, = h.complete(counts)  # Persisted before any ledger/cart commit.
        assert candidate.evidence["recovered_bundle_items"] == {MILO: 2}
    fusion = SensorFusionEngine(catalog=h.catalog, shelves=h.shelves, config=SensorFusionConfig())
    processor = EdgeEventProcessor(fusion=fusion, ledger=h.ledger, reducer=TempCartReducer(h.catalog))
    processor.start_session("session-1")
    worker = DeferredWorker()
    vision = ShelfVisionCoordinator(
        worker=worker, ledger=h.ledger, shelves=h.shelves, fusion=fusion,
        burst_frames=1, baseline_frames=3, final_frames=3, active_shelves=("shelf_2",),
        cart_quantity_provider=lambda sku: processor.cart.quantity_of(sku),
    )
    assert vision.start_session("session-1")
    if during_retry:
        assert worker.jobs[0][1:3] == ("interaction_retry", 2)
        worker.jobs[0][3].set_result(inventory("shelf_2", counts, sequences=(3, 4)))
    else:
        assert worker.jobs == []  # Accepted images require no new inference.
    recovered, = vision.poll_interactions()
    result, = processor.handle_vision(recovered)
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 2
    if not during_retry:
        assert recovered == candidate
    # Crash before acknowledgement: ledger-owned parent is skipped on restart.
    assert processor.start_session("session-1").quantity_of(MILO) == (0 if returning else 2)
    vision.start_session("session-1")
    assert vision.poll_interactions() == []
    assert processor.handle_weight(weight) == []
    assert processor.handle_vision(recovered) == []
    assert processor.cart.quantity_of(MILO) == (0 if returning else 2)
    assert h.ledger.list_session("session-1")[-1].result == result


def test_quantity_recovery_precedes_visual_retry_even_when_retry_disabled(tmp_path):
    h = Harness(tmp_path)
    h.vision._retry_enabled = False
    h.submit(-366)
    result, = h.commit(h.complete({MILO: 3, PEPSI: 2}))
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 2
    assert result.evidence["recovery_mode"] == "weight_guided_quantity_completion"
    assert len(h.worker.jobs) == 1


def test_return_recovery_fails_shut_without_cart_provider(tmp_path):
    h = Harness(tmp_path)
    pickup_two(h)
    h.vision._cart_quantity_provider = None
    _, candidates = retry(h, 365, {MILO: 3, PEPSI: 2})
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert h.processor.cart.quantity_of(MILO) == 2


def test_cart_rechecked_at_commit_rejects_entire_recovered_bundle(tmp_path):
    h = Harness(tmp_path)
    pickup_two(h)
    _, candidates = retry(h, 365, {MILO: 3, PEPSI: 2})
    assert candidates[0].evidence["recovered_bundle_items"] == {MILO: 2}
    assert h.processor.cart.remove_item(MILO)  # Simulate quantity changing before commit.
    result, = h.commit(candidates)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "return_quantity_exceeds_cart_quantity"
    assert h.processor.cart.quantity_of(MILO) == 1
