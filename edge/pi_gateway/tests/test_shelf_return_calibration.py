from concurrent.futures import Future
from dataclasses import replace
import logging

import pytest

from backend_client import BackendInventorySnapshot
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, NABATI, POCKY, TH
from models import FusionStatus
from product_catalog import load_default_catalog
from final_reconciliation import FinalInventoryReconciler


def calibration(mean, tolerance=7):
    return {"unit_weight_grams": mean, "weight_tolerance_grams": tolerance,
            "weight_mean_grams": mean, "weight_std_dev_grams": 1,
            "weight_min_grams": mean - 2, "weight_max_grams": mean + 2,
            "weight_sample_count": 20}


def capture_backend_baseline(shop, metadata, session_id="backend-calibrated"):
    shop.vision.end_session()
    shop.processor.start_session(session_id)
    shop.vision.start_session(session_id)
    stock = Future()
    stock.set_result(BackendInventorySnapshot(shop.stock, metadata))
    shop.vision._inventory_provider = lambda: stock
    shop.vision.request_baseline()
    for shelf, _, future in shop.jobs:
        if not future.done():
            future.set_result(shop.inventory(shelf, shop.stock[shelf]))
    return shop.vision.poll_baseline()


def test_backend_calibration_confirms_shelf_two_pickup_return_and_next_th_pickup(tmp_path, caplog):
    s = Shop(tmp_path / "ledger.db")
    caplog.set_level(logging.INFO)
    # Explicit backend measurements, NOT values learned from one log/event.
    assert capture_backend_baseline(s, {NABATI: calibration(64), TH: calibration(130, 10)})
    stock = s.stock["shelf_2"]
    for delta, counts, sku in [
        (-64, {**stock, NABATI: 0}, NABATI),
        (64, stock, NABATI),
        (-130, {**stock, TH: 1}, TH),
        (130, stock, TH),
    ]:
        event = s.submit("shelf_2", delta)
        candidates = s.complete(counts)
        result, = s.commit(candidates)
        assert result.status == FusionStatus.CONFIRMED and result.sku_id == sku
        assert s.processor.handle_weight(event) == []
        assert s.processor.handle_vision(candidates[0]) == []
    assert s.processor.cart.total_quantity == s.processor.cart.uncertain_events == 0
    assert len(s.sent) == 4
    assert "PRODUCT_CALIBRATION_APPLIED" in caplog.text
    assert "expected_g=64.00 tolerance_g=7.00" in caplog.text
    assert s.ledger.load_vision_state("backend-calibrated").baseline["shelf_2"]["weight_calibration"][NABATI]["weight_mean_grams"] == 64


def test_calibration_frozen_for_restart_and_final_reconciliation(tmp_path, caplog):
    s = Shop(tmp_path / "ledger.db")
    assert capture_backend_baseline(s, {NABATI: calibration(64)})
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -64)
    s.commit(s.complete({**stock, NABATI: 0}))
    # A new process starts with the unchanged canonical catalog (Nabati 52g).
    s.catalog = load_default_catalog(s.shelves)
    s.fusion.catalog = s.catalog
    s.vision = s.coordinator()
    caplog.set_level(logging.INFO)
    assert s.vision.start_session("backend-calibrated")
    assert s.catalog.get_by_sku(NABATI).calibration_mean_g == 64
    s.processor.start_session("backend-calibrated")
    s.submit("shelf_2", 64)
    returned, = s.commit(s.complete(stock))
    assert returned.status == FusionStatus.CONFIRMED
    assert s.processor.cart.total_quantity == s.processor.cart.uncertain_events == 0
    reconciler = FinalInventoryReconciler(s.catalog, s.shelves)
    assert reconciler.reconcile(session_id="backend-calibrated", baseline=s.vision.state.baseline,
        final=s.vision.state.baseline, ledger_results=s.processor.session_results()) == []
    assert "PRODUCT_CALIBRATION_RESTORED" in caplog.text


def test_invalid_calibration_blocks_unlock_without_partial_catalog_update(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    bad = {**calibration(130), "weight_tolerance_grams": -1}
    assert capture_backend_baseline(s, {NABATI: calibration(64), TH: bad}) is False
    assert not s.vision.state.baseline_valid
    assert s.vision.state.status == "baseline_invalid"
    assert s.catalog.get_by_sku(NABATI).calibration_mean_g is None
    assert s.processor.cart.total_quantity == 0


def test_calibration_refreshes_only_at_next_valid_session_baseline(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    assert capture_backend_baseline(s, {NABATI: calibration(64)}, session_id="customer-a")
    s.vision._inventory_provider = lambda: pytest.fail("Must not fetch calibration mid-shopping")
    assert not s.vision.request_baseline()
    assert s.catalog.get_by_sku(NABATI).calibration_mean_g == 64
    assert capture_backend_baseline(s, {NABATI: calibration(66)}, session_id="customer-b")
    assert s.catalog.get_by_sku(NABATI).calibration_mean_g == 66
    assert s.ledger.load_vision_state("customer-a").baseline["shelf_2"]["weight_calibration"][NABATI]["weight_mean_grams"] == 64
    assert s.ledger.load_vision_state("customer-b").baseline["shelf_2"]["weight_calibration"][NABATI]["weight_mean_grams"] == 66


@pytest.mark.parametrize("key,value", [
    ("unit_weight_grams", 0), ("weight_mean_grams", float("nan")),
    ("weight_tolerance_grams", True), ("weight_std_dev_grams", -1),
    ("weight_min_grams", 200), ("weight_max_grams", 10),
    ("weight_sample_count", True),
])
def test_invalid_weight_metadata_is_rejected(key, value):
    catalog = load_default_catalog()
    with pytest.raises(ValueError):
        catalog.apply_weight_calibration({NABATI: {**calibration(64), key: value}})
    assert catalog.get_by_sku(NABATI).unit_weight_grams == 52


def test_default_64g_return_is_not_forced_confirmed_and_does_not_poison_independent_th_events(tmp_path, caplog):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -52)
    s.commit(s.complete({**stock, NABATI: 0}))
    s.submit("shelf_2", 64)
    assert s.complete(stock) == []
    bad, = s.commit(s.complete(stock))
    assert bad.status == FusionStatus.UNRESOLVED
    assert bad.evidence["reason"] == "aggregate_weight_mismatch"
    # Simulate the 15-second gap in the hardware log. The old return is still
    # uncertain, but its unchanged image delta isn't a new mixed movement.
    s.processor.start_session("shop")
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    caplog.set_level(logging.INFO)
    for delta, counts in [(-113, {**stock, TH: 1}), (113, stock)]:
        s.submit("shelf_2", delta)
        candidates = s.complete(counts)
        result, = s.commit(candidates)
        assert result.status == FusionStatus.CONFIRMED and result.sku_id == TH
        assert candidates[0].evidence["historical_unresolved_event_ids"] == [bad.event_id]
    assert s.processor.cart.quantity_of(NABATI) == 1  # Unproven return not removed.
    assert s.processor.cart.quantity_of(TH) == 0
    assert s.processor.cart.uncertain_events == 1  # Checkout remains blocked.
    assert len(s.ledger.list_session("shop", status=FusionStatus.UNRESOLVED)) == 1
    assert "INTERACTION_PRIOR_UNRESOLVED_ISOLATED" in caplog.text


def test_isolated_th_130g_still_requires_compatible_calibration(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -52)
    s.commit(s.complete({**stock, NABATI: 0}))
    s.submit("shelf_2", 64)
    assert s.complete(stock) == []
    s.commit(s.complete(stock))
    s.submit("shelf_2", -130)
    assert s.complete({**stock, TH: 1}) == []
    result, = s.commit(s.complete({**stock, TH: 1}))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "aggregate_weight_mismatch"  # Not mixed_direction_bundle.
    assert s.processor.cart.quantity_of(TH) == 0
    assert s.processor.cart.uncertain_events == 2


@pytest.mark.parametrize("defect", ["new_opposite_change", "weight_gap", "uncertain_same_sku", "low_confidence"])
def test_prior_isolation_does_not_hide_new_conflicting_evidence(tmp_path, defect):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -52)
    s.commit(s.complete({**stock, NABATI: 0}))
    s.submit("shelf_2", 64)
    assert s.complete(stock) == []
    s.commit(s.complete(stock))
    observed = {**stock, TH: 1}
    if defect == "new_opposite_change":
        observed[NABATI] = 2  # Another simultaneous return, not the historical one.
    elif defect == "weight_gap":
        s.weights["shelf_2"] += 20
    elif defect == "uncertain_same_sku":
        observed[NABATI] = 0
    elif defect == "low_confidence":
        original = s.inventory
        s.inventory = lambda shelf, counts: replace(original(shelf, counts), confidences={TH: .2, NABATI: .2})
    s.submit("shelf_2", -113)
    assert s.complete(observed) == []
    result, = s.commit(s.complete(observed))
    assert result.status == FusionStatus.UNRESOLVED
    assert s.processor.cart.quantity_of(TH) == 0


def test_mismatched_baseline_does_not_apply_calibration(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.stock["shelf_2"][NABATI] = 0
    s.vision.end_session()
    s.vision.start_session("mismatch")
    stock = Future()
    stock.set_result(BackendInventorySnapshot({**s.stock, "shelf_2": {**s.stock["shelf_2"], NABATI: 1}}, {NABATI: calibration(64)}))
    s.vision._inventory_provider = lambda: stock
    s.vision.request_baseline()
    for shelf, _, future in s.jobs:
        if not future.done():
            future.set_result(s.inventory(shelf, s.stock[shelf]))
    assert s.vision.poll_baseline() is False
    assert s.catalog.get_by_sku(NABATI).calibration_mean_g is None


def test_restart_before_ack_preserves_uncertain_sku_conflict_and_does_not_confirm_it(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -52)
    s.commit(s.complete({**stock, NABATI: 0}))
    s.submit("shelf_2", 64)
    assert s.complete(stock) == []
    s.commit(s.complete(stock))
    # The disputed SKU moves again during a new TH event: no clean anchor.
    s.submit("shelf_2", -113)
    current = {**stock, NABATI: 0, TH: 1}
    assert s.complete(current) == []
    candidate, = s.complete(current)
    rejected, = s.processor.handle_vision(candidate)  # Crash before catch-up/ACK.
    assert rejected.evidence["reason"] == "unresolved_inventory_reference_conflict"
    assert rejected.status == FusionStatus.UNRESOLVED
    s.processor.start_session("shop")
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    recovered, = s.vision.poll_interactions()
    assert recovered.evidence["valid"] is False
    assert s.commit([recovered]) == []
    assert s.processor.cart.quantity_of(TH) == 0
    assert s.processor.cart.quantity_of(NABATI) == 1
    assert s.processor.cart.uncertain_events == 2


def test_quantity_recovery_and_final_reconciliation_cannot_borrow_historical_return(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -52)
    s.commit(s.complete({**stock, NABATI: 0}))
    s.submit("shelf_2", 64)
    assert s.complete(stock) == []
    s.commit(s.complete(stock))
    s.submit("shelf_2", -113)
    s.commit(s.complete({**stock, TH: 1}))
    s.submit("shelf_2", 165)  # TH+Nabati mass, but only a NEW TH return is visible.
    assert s.complete(stock) == []
    candidate, = s.complete(stock)
    result, = s.commit([candidate])
    assert result.status == FusionStatus.UNRESOLVED
    assert candidate.evidence["recovered_bundle_items"] == {}
    assert s.processor.cart.quantity_of(NABATI) == s.processor.cart.quantity_of(TH) == 1
    assert s.processor.cart.uncertain_events == 2
    reconciler = FinalInventoryReconciler(s.catalog, s.shelves)
    final = {shelf: s.inventory(shelf, counts) for shelf, counts in s.stock.items()}
    results = reconciler.reconcile(session_id="shop", baseline=s.vision.state.baseline,
                                  final=final, ledger_results=s.processor.session_results())
    assert results and all(result.status == FusionStatus.UNRESOLVED for result in results)
