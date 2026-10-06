from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace

import pytest

from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI, NABATI, POCKY, TH
from edge.pi_gateway.tests.test_demo_baseline_startup import build_controller, quiet_polls, fresh_snapshot_polls
from edge.pi_gateway.tests.legacy_shelf_layout import previous_demo_shelf_configuration
from final_reconciliation import FinalInventoryReconciler
from models import FusionStatus
from shelf_vision import ShelfVisionCoordinator


def delay_retry(shop, seconds=.5):
    shop.vision._retry_delay_seconds = seconds


def two_shelf_controller(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch, shelves=previous_demo_shelf_configuration())
    h.controller._settings = replace(h.settings, active_shelves=("shelf_1", "shelf_2"))
    h.stock = {"shelf_1": {MILO: 2, PEPSI: 2}, "shelf_2": {NABATI: 1, POCKY: 1, TH: 1}}
    h.detected_shelves = {shelf: dict(counts) for shelf, counts in h.stock.items()}
    h.detected_shelves["shelf_2"][TH] = 0
    def submit(shelf, *, purpose, frame_count):
        h.jobs.append((shelf, purpose, frame_count))
        result = Future()
        result.set_result(replace(h.vision_inventory(shelf), frame_sequences=(len(h.jobs),)))
        return result
    from models import ShelfInventory
    h.vision_inventory = lambda shelf: ShelfInventory(shelf, dict(h.detected_shelves[shelf]),
        {sku: .95 for sku, qty in h.detected_shelves[shelf].items() if qty}, h.clock[0])
    def backend_inventory():
        result = Future()
        result.set_result(h.stock)
        return result
    h.vision._active_shelves = ("shelf_1", "shelf_2")
    h.vision._worker = SimpleNamespace(submit=submit)
    h.vision._inventory_provider = backend_inventory
    h.vision._fusion = h.processor._fusion
    return h


def test_baseline_mismatch_weight_movements_never_become_cart_or_unresolved_events(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    h = two_shelf_controller(tmp_path, monkeypatch)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    assert h.vision.state.status == "baseline_invalid"
    assert "UNLOCK" not in h.commands
    for weight in (120, 231.5):
        h.snapshot_weights["shelf_2"] = weight
        # A sensor change line is immediate; subsequent real snapshots fill
        # the full stable window without turning priming into commerce.
        h.clock[0] += .01
        h.controller._handle_weight(weight, shelf_id="shelf_2")
        fresh_snapshot_polls(h, 7)
    assert h.detector.is_stable("shelf_2")
    assert h.detector.reference_weight("shelf_2") == 231.5
    assert h.processor.cart.total_quantity == h.processor.cart.uncertain_events == 0
    assert h.ledger.list_session(h.session.session_id) == []
    assert h.processor._fusion._weights == []
    assert all(purpose == "baseline" for _, purpose, _ in h.jobs)
    assert "WEIGHT_ONSET onset=" not in caplog.text
    assert "WEIGHT_EVENT id=" not in caplog.text
    assert "vision_evidence_missing" not in caplog.text
    h.detected_shelves["shelf_2"][TH] = 1
    quiet_polls(h, 12)
    assert h.vision.state.baseline_valid
    assert h.commands.count("UNLOCK") == 1
    assert h.processor.cart.uncertain_events == 0
    # A real post-baseline shelf 2 pickup still adds immediately before close.
    h.detected_shelves["shelf_2"][NABATI] = 0
    h.controller._handle_weight(186, shelf_id="shelf_2")
    quiet_polls(h, 12)
    assert h.processor.cart.quantity_of(NABATI) == 1
    assert h.processor.cart.uncertain_events == 0
    assert h.controller.session.door_closed_at is None


def test_occluded_nabati_pickup_retries_after_nonblocking_grace_then_updates_cart(tmp_path, monkeypatch, caplog):
    s = Shop(tmp_path / "ledger.db")
    clock = [100.0]
    monkeypatch.setattr("shelf_vision.time.monotonic", lambda: clock[0])
    caplog.set_level("INFO")
    delay_retry(s)
    original = s.stock["shelf_2"]
    s.submit("shelf_2", -45.5)
    assert s.complete({**original, NABATI: 0, TH: 0}) == []
    assert len(s.jobs) == 1  # No model job during grace period.
    assert s.vision.has_pending_interactions
    assert s.processor.cart.total_quantity == 0
    clock[0] += .49
    assert s.vision.poll_interactions() == []
    assert len(s.jobs) == 1
    clock[0] += .02
    assert s.vision.poll_interactions() == []
    assert s.jobs[-1][1] == "interaction_retry"
    candidate, = s.complete({**original, NABATI: 0})  # TH reappears after hand clears.
    result, = s.commit([candidate])
    assert result.status == FusionStatus.CONFIRMED and result.sku_id == NABATI
    assert s.processor.cart.quantity_of(NABATI) == 1
    assert s.processor.cart.uncertain_events == 0
    assert "INTERACTION_RETRY_DEFERRED" in caplog.text
    assert "INTERACTION_RETRY_CAPTURE_STARTED" in caplog.text
    s.submit("shelf_2", 45.5)
    returned, = s.commit(s.complete(original))
    assert returned.status == FusionStatus.CONFIRMED
    assert s.processor.cart.total_quantity == 0
    assert len(s.sent) == 2


def test_other_shelf_single_frame_fast_path_does_not_wait_for_delayed_retry(tmp_path, monkeypatch):
    s = Shop(tmp_path / "ledger.db")
    clock = [100.0]
    monkeypatch.setattr("shelf_vision.time.monotonic", lambda: clock[0])
    delay_retry(s)
    s.submit("shelf_2", -45.5)
    assert s.complete({**s.stock["shelf_2"], NABATI: 0, TH: 0}) == []
    s.submit("shelf_1", -190)
    result, = s.commit(s.complete({MILO: 1, PEPSI: 2}))
    assert result.status == FusionStatus.CONFIRMED and result.sku_id == MILO
    assert len(s.jobs) == 2
    assert s.processor.cart.quantity_of(MILO) == 1


def no_net_pair(s, *, delta=-45.5, returned_delta=45.5, counts=None):
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", delta)
    assert s.complete(stock) == []
    s.commit(s.complete(stock))  # Returned already; no usable pickup image.
    s.submit("shelf_2", returned_delta)
    final = stock if counts is None else counts
    assert s.complete(final) == []
    return s.complete(final)


def test_rapid_nabati_pickup_putback_before_vision_has_no_fake_cart_or_unresolved(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    candidates = no_net_pair(s)
    results = s.commit(candidates)
    audit, = [result for result in results if result.status == FusionStatus.NO_CHANGE]
    assert audit.quantity == 0 and audit.sku_id is None
    assert len(audit.evidence["resolves_unresolved_event_ids"]) == 2
    assert s.processor.cart.total_quantity == s.processor.cart.uncertain_events == 0
    assert s.ledger.list_session("shop", status=FusionStatus.UNRESOLVED) == []
    assert s.ledger.list_pending_confirmed() == []
    assert s.sent == []  # No fabricated backend product_interaction.
    assert s.processor.handle_vision(candidates[0]) == []
    assert s.processor.commit_reconciliation([audit]) == []
    s.processor.start_session("shop")
    assert s.processor.cart.total_quantity == s.processor.cart.uncertain_events == 0
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    final = {shelf: s.inventory(shelf, stock) for shelf, stock in s.stock.items()}
    assert FinalInventoryReconciler(s.catalog, s.shelves).reconcile(
        session_id="shop", baseline=s.vision.state.baseline, final=final, ledger_results=s.processor.session_results()) == []


def test_restart_after_putback_ledger_commit_before_resolution_recovers_no_net_safely(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    candidate, = no_net_pair(s)
    s.processor.handle_vision(candidate)  # Crash before coordinator resolution/ACK.
    assert s.processor.cart.uncertain_events == 2
    s.processor.start_session("shop")
    s.vision = s.coordinator()
    s.vision.start_session("shop")
    recovered = s.commit(s.vision.poll_interactions())
    assert any(result.status == FusionStatus.NO_CHANGE for result in recovered)
    assert s.processor.cart.uncertain_events == s.processor.cart.total_quantity == 0
    assert s.sent == []


def test_no_net_nabati_pair_preserves_confirmed_milo_cart_on_other_shelf(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    s.commit(s.complete({MILO: 1, PEPSI: 2}))
    s.commit(no_net_pair(s))
    assert s.processor.cart.quantity_of(MILO) == 1
    assert s.processor.cart.quantity_of(NABATI) == 0
    assert s.processor.cart.uncertain_events == 0
    assert len(s.sent) == 1


def test_no_net_weight_noise_uses_existing_shelf_stability_tolerance_only(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.vision._weight_noise_tolerance_g = 6
    s.commit(no_net_pair(s, returned_delta=46))
    assert s.processor.cart.total_quantity == s.processor.cart.uncertain_events == 0
    assert s.sent == []


@pytest.mark.parametrize("defect", ["unbalanced", "zero_frame", "stock_differs", "stale_frame", "low_confidence", "weight_gap", "too_slow"])
def test_no_net_resolution_requires_full_fresh_inventory_and_continuous_balanced_weights(tmp_path, monkeypatch, defect):
    s = Shop(tmp_path / "ledger.db")
    stock = s.stock["shelf_2"]
    s.submit("shelf_2", -45.5)
    assert s.complete(stock) == []
    first = s.commit(s.complete(stock))[0]
    if defect == "weight_gap":
        s.weights["shelf_2"] += 10
    if defect == "too_slow":
        # Exercise physical interval without sleeping the test suite.
        monkeypatch.setattr("shelf_vision.time.monotonic", lambda: first.timestamp_monotonic + 10)
    s.submit("shelf_2", 35.5 if defect == "unbalanced" else 45.5)
    counts = {sku: 0 for sku in stock} if defect == "zero_frame" else dict(stock)
    if defect == "stock_differs":
        counts[TH] = stock[TH] - 1
    inventory = s.inventory("shelf_2", counts)
    if defect == "stale_frame":
        inventory = replace(inventory, frame_captured_at_monotonic=first.timestamp_monotonic - 1)
    elif defect == "low_confidence":
        inventory = replace(inventory, confidences={sku: .2 for sku in stock})
    s.jobs[-1][2].set_result(inventory)
    assert s.vision.poll_interactions() == []
    s.jobs[-1][2].set_result(inventory)
    results = s.commit(s.vision.poll_interactions())
    assert all(result.status != FusionStatus.NO_CHANGE for result in results)
    assert s.processor.cart.uncertain_events > 0
    assert s.sent == []


def test_delayed_retry_survives_restart_and_stays_bounded(tmp_path, monkeypatch):
    s = Shop(tmp_path / "ledger.db")
    clock = [100.0]
    monkeypatch.setattr("shelf_vision.time.monotonic", lambda: clock[0])
    delay_retry(s)
    s.submit("shelf_2", -45.5)
    bad = {**s.stock["shelf_2"], NABATI: 0, TH: 0}
    assert s.complete(bad) == []
    assert s.ledger.load_vision_state("shop").pending_interactions[0]["retry_deferred"]
    old_jobs = len(s.jobs)
    s.processor.start_session("shop")
    s.vision = ShelfVisionCoordinator(worker=s.vision._worker, ledger=s.ledger, shelves=s.shelves,
        fusion=s.fusion, burst_frames=1, baseline_frames=3, final_frames=3, retry_delay_seconds=.5)
    assert s.vision.start_session("shop")
    assert len(s.jobs) == old_jobs
    clock[0] += .51
    s.vision.poll_interactions()
    assert len(s.jobs) == old_jobs + 1
    rejected, = s.commit(s.complete(bad))
    assert rejected.status == FusionStatus.UNRESOLVED
    for _ in range(5):
        clock[0] += 10
        assert s.vision.poll_interactions() == []
    assert len(s.jobs) == old_jobs + 1


@pytest.mark.parametrize("delay", [-1, float("nan"), float("inf"), 6])
def test_invalid_retry_delays_fail_at_configuration(tmp_path, delay):
    s = Shop(tmp_path / "ledger.db")
    with pytest.raises(ValueError):
        ShelfVisionCoordinator(worker=s.vision._worker, ledger=s.ledger, shelves=s.shelves,
                               burst_frames=1, baseline_frames=3, final_frames=3, retry_delay_seconds=delay)
