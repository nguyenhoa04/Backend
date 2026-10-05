from collections import deque
from dataclasses import replace
from types import SimpleNamespace
import time

import pytest

from camera_pipeline import CapturedFrame
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI, NABATI, POCKY
from inference_scheduler import InferenceJob, InferenceWorker, ModelDetection
from models import FusionStatus
from shelf_config import load_default_shelf_configuration


class InventoryCamera:
    def __init__(self, frames):
        self.frames = deque(frames)
        self.sequence = 0
        self.shelf_ids = ("shelf_1", "shelf_2")

    def latest_sequence(self, shelf):
        return self.sequence

    def latest_after(self, shelf, sequence, **kwargs):
        if not self.frames:
            return None
        self.sequence += 1
        assert self.sequence > sequence
        return CapturedFrame(self.sequence, time.monotonic(), self.frames.popleft())


def worker_for(shop, frames):
    camera = InventoryCamera(frames)
    engine = SimpleNamespace(infer=lambda counts: [ModelDetection(sku, .95)
        for sku, quantity in counts.items() for _ in range(quantity)], close=lambda: None)
    worker = InferenceWorker(cameras=camera, catalog=shop.catalog, shelves=shop.shelves,
        engine_factory=lambda: engine)
    worker._engine = engine
    return worker, camera


def inventory(worker, purpose="interaction_retry", frames=2):
    return worker._execute(InferenceJob("shelf_1", purpose, frames, time.monotonic()))


def complete_inventory(shop, result):
    shop.jobs[-1][2].set_result(result)
    return shop.vision.poll_interactions()


def test_milo_then_pepsi_flicker_then_both_returns_update_immediately_and_recover(tmp_path, caplog):
    caplog.set_level("INFO")
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration())
    shop.submit("shelf_1", -190)
    milo, = shop.commit(shop.complete({MILO: 1, PEPSI: 2}))
    assert milo.status == FusionStatus.CONFIRMED
    # The hardware sequence: 844 -> 516 = -328g. An occluded Milo
    # contaminates the first Pepsi image, then the two retry frames disagree.
    weight = shop.submit("shelf_1", -328)
    assert shop.complete({MILO: 0, PEPSI: 1}) == []
    worker, camera = worker_for(shop, [
        {MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1},
    ])
    result = inventory(worker)
    assert result.valid and result.counts == {MILO: 1, PEPSI: 1}
    assert result.frame_sequences == (1, 2, 3) and not camera.frames
    candidate, = complete_inventory(shop, result)
    pepsi, = shop.commit([candidate])
    assert pepsi.status == FusionStatus.CONFIRMED and pepsi.sku_id == PEPSI
    assert shop.processor.cart.quantity_of(MILO) == shop.processor.cart.quantity_of(PEPSI) == 1
    assert shop.processor.cart.uncertain_events == 0
    assert shop.vision.state.status == "door_open"  # No final reconciliation.
    assert shop.processor.handle_weight(weight) == []
    assert shop.processor.handle_vision(candidate) == []
    assert "INTERACTION_VOTE_TIEBREAK" in caplog.text
    assert "frames=3 " in caplog.text  # Timing counts actual model executions.
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("shop")
    shop.processor.start_session("shop")
    assert shop.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    for delta, counts, sku in [(190, {MILO: 2, PEPSI: 1}, MILO), (326, {MILO: 2, PEPSI: 2}, PEPSI)]:
        shop.submit("shelf_1", delta)
        returned, = shop.commit(shop.complete(counts))
        assert returned.status == FusionStatus.CONFIRMED and returned.sku_id == sku
    assert shop.processor.cart.total_quantity == shop.processor.cart.uncertain_events == 0
    assert len(shop.sent) == 4


@pytest.mark.parametrize("purpose,frames", [("interaction", 1), ("interaction_retry", 2), ("baseline", 3), ("final", 3)])
def test_stable_inventory_never_adds_a_frame(tmp_path, purpose, frames, caplog):
    caplog.set_level("INFO")
    shop = Shop(tmp_path / "ledger.db")
    worker, camera = worker_for(shop, [{MILO: 1, PEPSI: 1}] * (frames + 1))
    result = inventory(worker, purpose, frames)
    assert result.valid and len(result.frame_sequences) == frames
    assert len(camera.frames) == 1
    assert "INTERACTION_VOTE_TIEBREAK" not in caplog.text


@pytest.mark.parametrize("last", [None, {MILO: 2, PEPSI: 1}, {MILO: 0, PEPSI: 1}])
def test_tiebreak_cannot_force_confirmation_without_complete_compatible_vision(tmp_path, last):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -328)
    assert shop.complete({MILO: 0, PEPSI: 1}) == []
    frames = [{MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}]
    if last is not None:
        frames.append(last)
    worker, _ = worker_for(shop, frames)
    result = inventory(worker)
    assert len(result.frame_sequences) <= 3  # Bounded, no continuous retry.
    candidate, = complete_inventory(shop, result)
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0 and shop.sent == []


def test_low_confidence_tiebreak_does_not_confirm_cart(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -328)
    assert shop.complete({MILO: 0, PEPSI: 1}) == []
    worker, _ = worker_for(shop, [{MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1}])
    result = replace(inventory(worker), confidences={MILO: .95, PEPSI: .2})
    candidate, = complete_inventory(shop, result)
    rejected, = shop.commit([candidate])
    assert rejected.status == FusionStatus.UNRESOLVED
    assert shop.processor.cart.total_quantity == 0


@pytest.mark.parametrize("returning", [False, True])
def test_multi_item_bundle_still_requires_the_entire_weight_after_tiebreak(tmp_path, returning):
    shop = Shop(tmp_path / "ledger.db")
    if returning:
        shop.submit("shelf_1", -525)
        assert len(shop.commit(shop.complete({MILO: 1, PEPSI: 1}))) == 2
    shop.submit("shelf_1", 525 if returning else -525)
    # All-zero occlusion cannot be recovered by reducing visual lower bounds.
    # A single visible SKU +525g is already safely completed by existing
    # weight-guided quantity recovery, so it would not enter the retry path.
    assert shop.complete({MILO: 0, PEPSI: 0}) == []
    target = {MILO: 2, PEPSI: 2} if returning else {MILO: 1, PEPSI: 1}
    worker, _ = worker_for(shop, [target, {**target, MILO: target[MILO] - 1}, target])
    result = inventory(worker)
    candidates = complete_inventory(shop, result)
    confirmed = shop.commit(candidates)
    assert len(confirmed) == 2 and all(item.status == FusionStatus.CONFIRMED for item in confirmed)
    assert shop.processor.cart.total_quantity == (0 if returning else 2)
    assert shop.processor.cart.uncertain_events == 0


def test_unknown_labels_cannot_be_voted_away_by_extra_capture(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    worker, camera = worker_for(shop, [{"unknown": 1, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1}])
    result = inventory(worker)
    assert not result.valid and result.invalid_reason == "unknown_labels:unknown"
    assert result.frame_sequences == (1, 2) and len(camera.frames) == 1


def test_restart_during_retry_requeues_bounded_tiebreak_without_duplicate_pepsi(tmp_path):
    shop = Shop(tmp_path / "ledger.db")
    shop.submit("shelf_1", -190)
    shop.commit(shop.complete({MILO: 1, PEPSI: 2}))
    weight = shop.submit("shelf_1", -328)
    assert shop.complete({MILO: 0, PEPSI: 1}) == []
    pending = shop.ledger.load_vision_state("shop").pending_interactions
    assert len(pending) == 1 and pending[0]["retried"]
    shop.processor.start_session("shop")
    shop.vision = shop.coordinator()
    assert shop.vision.start_session("shop")
    assert shop.jobs[-1][:2] == ("shelf_1", "interaction_retry")
    worker, _ = worker_for(shop, [{MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1}])
    candidate, = complete_inventory(shop, inventory(worker))
    confirmed, = shop.commit([candidate])
    assert confirmed.status == FusionStatus.CONFIRMED and confirmed.sku_id == PEPSI
    assert shop.processor.cart.total_quantity == 2
    assert shop.processor.cart.uncertain_events == 0
    assert shop.processor.handle_weight(weight) == shop.processor.handle_vision(candidate) == []
    shop.processor.start_session("shop")
    assert shop.processor.cart.total_quantity == 2


def test_tiebreak_keeps_single_persistent_worker_and_next_shelf_job_serialized(tmp_path):
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration())
    worker, camera = worker_for(shop, [
        {MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1},
        {NABATI: 0, POCKY: 1},
    ])
    engine = worker._engine
    loads, closed = [], []
    worker._engine_factory = lambda: loads.append(True) or engine
    engine.close = lambda: closed.append(True)
    worker.start()
    try:
        first = worker.submit("shelf_1", purpose="interaction_retry", frame_count=2)
        second = worker.submit("shelf_2", purpose="interaction", frame_count=1)
        assert first.result(timeout=2).frame_sequences == (1, 2, 3)
        assert second.result(timeout=2).frame_sequences == (4,)
        assert worker.processed_shelves == ["shelf_1", "shelf_2"]
        assert len(loads) == 1 and not camera.frames
    finally:
        worker.stop()
    assert len(closed) == 1
