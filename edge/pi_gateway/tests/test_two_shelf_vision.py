from __future__ import annotations

import threading
import time
import importlib.util
from collections import deque
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import load_settings
from camera_pipeline import CapturedFrame
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from final_reconciliation import FinalInventoryReconciler
from inference_scheduler import InferenceWorker, ModelDetection
from models import (
    EventAction,
    FusionStatus,
    HardwareStatus,
    PlacementStatus,
    SessionContext,
    ShelfInventory,
    VisionCandidate,
    WeightEvent,
)
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_context import SessionContextStore
from session_controller import SessionController
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_shelf_configuration as load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator, ShelfVisionState
from temp_cart import TempCart, TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


SHELVES = load_default_shelf_configuration()
CATALOG = load_default_catalog(SHELVES)
# These focused fixtures use one stocked SKU per shelf. The fake backend below
# exposes that fixture stock; production always reads current cabinet inventory.
BASELINE_SHELVES = replace(SHELVES, shelves={
    shelf_id: replace(shelf, initial_quantities={
        "pocky_strawberry_38g": 3,
    } if shelf_id == "shelf_1" else {"pepsi_can_330ml": 2})
    for shelf_id, shelf in SHELVES.shelves.items()
})


def inventory(
    shelf_id: str,
    counts: dict[str, int],
    *,
    valid: bool = True,
    sequence: int = 1,
) -> ShelfInventory:
    return ShelfInventory(
        shelf_id=shelf_id,
        counts=counts,
        confidences={sku: 0.93 for sku, count in counts.items() if count > 0},
        captured_at_monotonic=10.0,
        frame_sequences=(sequence,),
        valid=valid,
        invalid_reason=None if valid else "unstable_counts",
    )


class StubWorker:
    def __init__(self, responses: dict[tuple[str, str], list[ShelfInventory]]) -> None:
        self.responses = responses

    def submit(self, shelf_id: str, *, purpose: str, frame_count: int):
        future: Future[ShelfInventory] = Future()
        future.set_result(self.responses[(purpose, shelf_id)].pop(0))
        return future


def coordinator(tmp_path, responses, *, active_shelves=None, shelves=BASELINE_SHELVES, backend_inventory=None) -> ShelfVisionCoordinator:
    def inventory_provider():
        future = Future()
        future.set_result(backend_inventory if backend_inventory is not None else {
            shelf_id: {sku: shelf.initial_quantities.get(sku, 0) for sku in shelf.expected_skus}
            for shelf_id, shelf in shelves.shelves.items()
            if active_shelves is None or shelf_id in active_shelves
        })
        return future
    return ShelfVisionCoordinator(
        worker=StubWorker(responses),
        ledger=EventLedger(tmp_path / "ledger.db"),
        shelves=shelves,
        burst_frames=3,
        baseline_frames=3,
        final_frames=3,
        active_shelves=active_shelves,
        inventory_provider=inventory_provider,
    )


def baseline_responses(*, valid: bool = True):
    return {
        ("baseline", "shelf_1"): [
            inventory("shelf_1", {"pocky_strawberry_38g": 3}, valid=valid)
        ],
        ("baseline", "shelf_2"): [
            inventory("shelf_2", {"pepsi_can_330ml": 2}, valid=valid)
        ],
    }


def capture_baseline(vision: ShelfVisionCoordinator) -> None:
    vision.start_session("session-1")
    assert vision.request_baseline()
    assert vision.poll_baseline() is True


def event(shelf_id: str, delta: float, event_id: str = "weight-1") -> WeightEvent:
    return WeightEvent(
        event_id=event_id,
        shelf_id=shelf_id,
        before_weight_g=500.0,
        after_weight_g=500.0 + delta,
        delta_weight_g=delta,
        timestamp_monotonic=20.0,
        sample_count=5,
    )


def fusion() -> SensorFusionEngine:
    return SensorFusionEngine(
        catalog=CATALOG,
        shelves=SHELVES,
        config=SensorFusionConfig(
            fusion_time_window_ms=2500,
            min_vision_confidence=0.75,
        ),
    )


@pytest.mark.parametrize("active_shelves", [("shelf_1",), ("shelf_1", "shelf_2")])
def test_idle_poll_once_does_not_call_session_vision_methods(monkeypatch, tmp_path, active_shelves):
    monkeypatch.setenv("AI_FUSION_ENABLED", "true")
    monkeypatch.setenv("ACTIVE_SHELVES", ",".join(active_shelves))
    settings = load_settings(str(tmp_path / "absent.env"))
    vision = coordinator(tmp_path, {}, active_shelves=active_shelves)
    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=EventLedger(tmp_path / "ledger.db"),
        reducer=TempCartReducer(CATALOG),
    )
    backend = Mock()
    bridge = Mock()
    bridge.read_line.return_value = None
    bridge.read_available_line.return_value = None
    controller = SessionController(
        settings=settings, bridge=bridge, backend=backend, catalog=CATALOG,
        edge_event_processor=processor,
        weight_event_detector=WeightEventDetector(WeightEventDetectorConfig()),
        shelf_vision=vision, final_reconciler=FinalInventoryReconciler(CATALOG, SHELVES),
    )
    # Isolate the asynchronous backend poll, but verify poll_once still invokes
    # pending-unlock handling and continues its idle UART/telemetry work.
    controller._check_pending_unlock = Mock()
    session_methods = (
        "request_baseline", "poll_baseline", "poll_interactions",
        "request_final_inventory", "poll_final_inventory", "mark_reconciled",
    )
    for method in session_methods:
        monkeypatch.setattr(vision, method, Mock(wraps=getattr(vision, method)))

    controller.poll_once()
    controller.poll_once()

    assert controller.session is None
    assert vision.state is None
    for method in session_methods:
        getattr(vision, method).assert_not_called()
    assert controller._check_pending_unlock.call_count == 2
    assert bridge.read_available_line.call_count == 2
    bridge.read_line.assert_not_called()
    assert backend.send_hardware_status.called


def test_baseline_inventory_capture_is_persisted(tmp_path) -> None:
    responses = baseline_responses()
    vision = coordinator(tmp_path, responses)
    capture_baseline(vision)

    persisted = EventLedger(tmp_path / "ledger.db").load_vision_state("session-1")
    assert persisted is not None
    assert persisted.status == "active"
    assert persisted.baseline["shelf_1"]["counts"]["pocky_strawberry_38g"] == 3
    assert persisted.baseline["shelf_2"]["counts"]["pepsi_can_330ml"] == 2


def test_invalid_baseline_blocks_unlock(tmp_path) -> None:
    vision = coordinator(tmp_path, baseline_responses(valid=False))
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is False

    unlocks: list[str] = []
    controller = SessionController.__new__(SessionController)
    controller._shelf_vision = vision
    controller._sessions = SessionContextStore()
    controller._sessions.start(
        SessionContext("session-1", "S1", "cabinet-1", "CAB-1", None, "authorized")
    )
    controller._bridge = SimpleNamespace(send_command=lambda command: unlocks.append(command) or True)

    assert controller.request_unlock() is False
    assert unlocks == []


@pytest.mark.parametrize("active_shelves", [("shelf_1",), ("shelf_1", "shelf_2")])
@pytest.mark.parametrize("detected", [
    {"th_true_milk_110ml": 0, "nabati_cheese_50g": 0, "pocky_strawberry_38g": 0},
    {"th_true_milk_110ml": 2, "nabati_cheese_50g": 2, "pocky_strawberry_38g": 1},
    {"th_true_milk_110ml": 2, "nabati_cheese_50g": 2, "pocky_strawberry_38g": 3},
    {"th_true_milk_110ml": 2, "nabati_cheese_50g": 2},
], ids=["all-zero", "under-count", "over-count", "missing-sku"])
def test_baseline_backend_mismatch_blocks_unlock_and_retries(
    tmp_path, caplog, active_shelves, detected,
):
    expected = {sku: 2 for sku in SHELVES.expected_skus("shelf_1")}
    shelves = replace(BASELINE_SHELVES, shelves={
        **BASELINE_SHELVES.shelves,
        "shelf_1": replace(SHELVES.shelves["shelf_1"], initial_quantities=expected),
    })
    responses = {
        ("baseline", "shelf_1"): [
            inventory("shelf_1", detected), inventory("shelf_1", expected),
        ],
    }
    if "shelf_2" in active_shelves:
        responses[("baseline", "shelf_2")] = [
            inventory("shelf_2", {"pepsi_can_330ml": 2}),
            inventory("shelf_2", {"pepsi_can_330ml": 2}),
        ]
    vision = coordinator(tmp_path, responses, active_shelves=active_shelves, shelves=shelves)
    vision.start_session("session-1")
    session = SessionContext("session-1", "S1", "cabinet-1", "CAB-1", None, "authorized")
    controller = SessionController.__new__(SessionController)
    controller._shelf_vision = vision
    controller._sessions = SessionContextStore()
    controller._sessions.start(session)
    controller._hardware = HardwareStatus("CAB-1", "PI-1")
    controller._weight_event_detector = SimpleNamespace(is_stable=lambda shelf_id: True)
    controller._edge_event_processor = None
    controller._pending_baseline_unlock = (session, {})
    controller._baseline_retry_at = 0.0
    controller._send_unlock = Mock(return_value=True)
    controller._bridge = Mock()

    # Inventory matching is isolated from the independently tested UART prime.
    controller._advance_baseline_weight_prime = lambda now: True

    controller._advance_vision_workflow()

    assert vision.state.status == "baseline_invalid"
    assert not vision.state.baseline_valid
    assert vision.state.baseline["shelf_1"].valid is False
    assert vision.state.baseline["shelf_1"].invalid_reason == "baseline_inventory_mismatch"
    if not any(detected.values()):
        assert vision.state.baseline["shelf_1"].confidences == {}
    assert "shelf=shelf_1 detected=" in caplog.text
    assert "backend=" in caplog.text
    persisted = EventLedger(tmp_path / "ledger.db").load_vision_state("session-1")
    assert persisted.status == "baseline_invalid"
    assert persisted.baseline["shelf_1"]["valid"] is False
    assert controller.request_unlock() is False
    controller._bridge.send_command.assert_not_called()
    controller._send_unlock.assert_not_called()
    assert controller._pending_baseline_unlock is not None

    controller._baseline_retry_at = 0.0
    controller._advance_vision_workflow()
    assert vision.state.status == "active"
    assert vision.state.baseline_valid
    assert controller._pending_baseline_unlock is None
    controller._send_unlock.assert_called_once()


def test_initial_quantity_validation_does_not_reject_empty_final_inventory(tmp_path):
    expected = dict(SHELVES.shelves["shelf_1"].initial_quantities)
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", expected)],
        ("final", "shelf_1"): [inventory("shelf_1", {sku: 0 for sku in expected})],
    }, active_shelves=("shelf_1",), shelves=SHELVES)
    capture_baseline(vision)
    vision.mark_door_closed()
    assert vision.request_final_inventory()
    final = vision.poll_final_inventory()
    assert final["shelf_1"].valid is True
    assert final["shelf_1"].confidences == {}
    assert vision.state.status == "final_ready"


def test_baseline_without_initial_quantities_preserves_inventory_validation(tmp_path):
    shelves = replace(SHELVES, shelves={
        **SHELVES.shelves,
        "shelf_1": replace(SHELVES.shelves["shelf_1"], initial_quantities={}),
    })
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {sku: 0 for sku in shelves.expected_skus("shelf_1")})],
    }, active_shelves=("shelf_1",), shelves=shelves)
    capture_baseline(vision)
    assert vision.state.baseline_valid


@pytest.mark.parametrize("active_shelves", [("shelf_1",), ("shelf_1", "shelf_2")])
def test_sequential_customers_use_fresh_backend_stock(tmp_path, caplog, active_shelves):
    stock = {shelf: {sku: 0 for sku in SHELVES.expected_skus(shelf)} for shelf in active_shelves}
    stock["shelf_1"]["th_true_milk_110ml"] = 2
    reads = []
    def read_stock():
        reads.append({shelf: dict(counts) for shelf, counts in stock.items()})
        future = Future()
        future.set_result(reads[-1])
        return future
    responses = {
        ("baseline", "shelf_1"): [
            inventory("shelf_1", {"th_true_milk_110ml": 2}),
            inventory("shelf_1", {"th_true_milk_110ml": 1}),
        ],
        ("interaction", "shelf_1"): [inventory("shelf_1", {"th_true_milk_110ml": 1})],
        ("final", "shelf_1"): [inventory("shelf_1", {"th_true_milk_110ml": 1})],
    }
    if "shelf_2" in active_shelves:
        responses[("baseline", "shelf_2")] = [inventory("shelf_2", {}), inventory("shelf_2", {})]
        responses[("final", "shelf_2")] = [inventory("shelf_2", {})]
    ledger = EventLedger(tmp_path / "ledger.db")
    vision = ShelfVisionCoordinator(
        worker=StubWorker(responses), ledger=ledger, shelves=SHELVES,
        burst_frames=3, baseline_frames=3, final_frames=3,
        active_shelves=active_shelves, inventory_provider=read_stock,
    )
    caplog.set_level("INFO")
    vision.start_session("customer-a")
    vision.request_baseline()
    assert vision.poll_baseline() is True
    weight = event("shelf_1", -115, "th-pickup")
    vision.submit_weight_event(weight)
    candidate = vision.poll_interactions()[0]
    assert candidate.sku_id == "th_true_milk_110ml"
    vision.mark_door_closed()
    vision.request_final_inventory()
    final = vision.poll_final_inventory()
    assert final["shelf_1"].counts["th_true_milk_110ml"] == 1
    # The backend finalizes confirmed movements. Its next read now contains the
    # updated stock rather than the seed quantity of three in SHELVES.
    stock["shelf_1"]["th_true_milk_110ml"] = 1
    vision.mark_reconciled()
    vision.end_session()
    assert vision.start_session("customer-b") is False
    vision.request_baseline()
    assert vision.poll_baseline() is True
    assert vision.state.baseline["shelf_1"].counts["th_true_milk_110ml"] == 1
    assert len(reads) == 2
    assert "BASELINE_INVENTORY_MATCH" in caplog.text
    assert ledger.load_vision_state("customer-a").baseline["shelf_1"]["counts"]["th_true_milk_110ml"] == 2
    assert ledger.load_vision_state("customer-b").baseline["shelf_1"]["counts"]["th_true_milk_110ml"] == 1


@pytest.mark.parametrize("stock_quantity,accepted", [(0, True), (1, False)])
def test_all_zero_baseline_requires_backend_zero_stock(tmp_path, stock_quantity, accepted):
    counts = {sku: 0 for sku in SHELVES.expected_skus("shelf_1")}
    backend_counts = {**counts, "th_true_milk_110ml": stock_quantity}
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", counts)],
    }, active_shelves=("shelf_1",), shelves=SHELVES,
       backend_inventory={"shelf_1": backend_counts})
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is accepted
    assert vision.state.baseline_valid is accepted
    assert vision.state.baseline["shelf_1"].confidences == {}


def test_backend_inventory_unavailable_blocks_baseline_and_can_retry(tmp_path):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",), backend_inventory={})
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is False
    assert not vision.state.baseline_valid
    assert vision.state.baseline["shelf_1"].invalid_reason == "backend_inventory_unavailable"


def test_seed_quantities_are_not_a_fallback_when_backend_is_missing(tmp_path):
    counts = dict(SHELVES.shelves["shelf_1"].initial_quantities)
    vision = ShelfVisionCoordinator(
        worker=StubWorker({("baseline", "shelf_1"): [inventory("shelf_1", counts)]}),
        ledger=EventLedger(tmp_path / "ledger.db"), shelves=SHELVES,
        burst_frames=3, baseline_frames=3, final_frames=3, active_shelves=("shelf_1",),
    )
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is False
    assert not vision.state.baseline_valid


def test_baseline_waits_for_async_inventory_then_retries_on_failure(tmp_path):
    future = Future()
    provider = Mock(return_value=future)
    vision = ShelfVisionCoordinator(
        worker=StubWorker({("baseline", "shelf_1"): [inventory("shelf_1", {})]}),
        ledger=EventLedger(tmp_path / "ledger.db"), shelves=SHELVES,
        burst_frames=3, baseline_frames=3, final_frames=3,
        active_shelves=("shelf_1",), inventory_provider=provider,
    )
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is None
    assert vision.poll_baseline() is None
    provider.assert_called_once()
    assert vision.state.status == "baseline_pending"
    future.set_exception(ConnectionError("backend unavailable"))
    assert vision.poll_baseline() is False
    assert vision.state.status == "baseline_invalid"


def test_restart_reuses_dynamic_baseline_without_backend_read(tmp_path):
    stock = {sku: 0 for sku in SHELVES.expected_skus("shelf_1")}
    stock["th_true_milk_110ml"] = 1
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", stock)],
    }, active_shelves=("shelf_1",), shelves=SHELVES,
       backend_inventory={"shelf_1": stock})
    capture_baseline(vision)
    restarted = ShelfVisionCoordinator(
        worker=StubWorker({}), ledger=EventLedger(tmp_path / "ledger.db"),
        shelves=SHELVES, burst_frames=3, baseline_frames=3, final_frames=3,
        active_shelves=("shelf_1",),
        inventory_provider=Mock(side_effect=AssertionError("Recovery must retain baseline")),
    )
    assert restarted.start_session("session-1")
    assert restarted.state.baseline["shelf_1"].counts == stock
    assert restarted.request_baseline() is False
    assert restarted.poll_baseline() is None
    restarted._inventory_provider.assert_not_called()


def test_shelf_1_pickup_uses_only_shelf_1_burst(tmp_path) -> None:
    responses = baseline_responses()
    responses[("interaction", "shelf_1")] = [
        inventory("shelf_1", {"pocky_strawberry_38g": 2}, sequence=4)
    ]
    vision = coordinator(tmp_path, responses)
    capture_baseline(vision)
    weight = event("shelf_1", -54.0)
    vision.submit_weight_event(weight)

    candidate = vision.poll_interactions()[0]
    result = fusion().fuse(candidate, weight)
    assert candidate.sku_id == "pocky_strawberry_38g"
    assert candidate.source_shelf == "shelf_1"
    assert result.status == FusionStatus.CONFIRMED


def test_shelf_2_pickup_uses_only_shelf_2_burst(tmp_path) -> None:
    responses = baseline_responses()
    responses[("interaction", "shelf_2")] = [
        inventory("shelf_2", {"pepsi_can_330ml": 1}, sequence=5)
    ]
    vision = coordinator(tmp_path, responses)
    capture_baseline(vision)
    weight = event("shelf_2", -345.0)
    vision.submit_weight_event(weight)

    candidate = vision.poll_interactions()[0]
    result = fusion().fuse(candidate, weight)
    assert candidate.sku_id == "pepsi_can_330ml"
    assert candidate.source_shelf == "shelf_2"
    assert result.status == FusionStatus.CONFIRMED


def test_return_uses_positive_delta_and_count_increase(tmp_path) -> None:
    responses = baseline_responses()
    responses[("interaction", "shelf_1")] = [
        inventory("shelf_1", {"pocky_strawberry_38g": 4}, sequence=6)
    ]
    vision = coordinator(tmp_path, responses)
    capture_baseline(vision)
    weight = event("shelf_1", 54.0)
    vision.submit_weight_event(weight)

    candidate = vision.poll_interactions()[0]
    result = fusion().fuse(candidate, weight)
    assert candidate.action == EventAction.RETURN
    assert candidate.destination_shelf == "shelf_1"
    assert result.status == FusionStatus.CONFIRMED


def test_wrong_shelf_return_is_confirmed_with_placement_warning() -> None:
    weight = event("shelf_2", 54.0)
    candidate = VisionCandidate(
        candidate_id="wrong-shelf-return",
        action=EventAction.RETURN,
        track_id=0,
        sku_id="pocky",
        stable_label_confidence=0.95,
        source_shelf=None,
        destination_shelf="shelf_2",
        trajectory=("shelf_2",),
        timestamp_monotonic=20.0,
        frame_seq=1,
    )
    result = fusion().fuse(candidate, weight)
    assert result.status == FusionStatus.CONFIRMED
    assert result.placement_status == PlacementStatus.WRONG_SHELF


def test_final_inventory_accepts_catalogued_wrong_shelf_product(tmp_path) -> None:
    responses = baseline_responses()
    responses[("final", "shelf_1")] = [
        inventory("shelf_1", {"pocky_strawberry_38g": 3})
    ]
    responses[("final", "shelf_2")] = [
        inventory(
            "shelf_2",
            {"pepsi_can_330ml": 2, "pocky_strawberry_38g": 1},
        )
    ]
    vision = coordinator(tmp_path, responses)
    capture_baseline(vision)
    vision.mark_door_closed()
    assert vision.request_final_inventory()
    assert vision.poll_final_inventory() is not None
    assert vision.state is not None
    assert vision.state.status == "final_ready"


def test_ai_weight_mismatch_is_unresolved() -> None:
    weight = event("shelf_1", -190.0)
    candidate = VisionCandidate(
        candidate_id="mismatch",
        action=EventAction.PICKUP,
        track_id=0,
        sku_id="pocky",
        stable_label_confidence=0.95,
        source_shelf="shelf_1",
        destination_shelf=None,
        trajectory=("shelf_1",),
        timestamp_monotonic=20.0,
        frame_seq=1,
    )
    assert fusion().fuse(candidate, weight).status == FusionStatus.UNRESOLVED


class FakeCameraManager:
    def __init__(self, frames: dict[str, list[str]]) -> None:
        self._frames = {shelf: deque(values) for shelf, values in frames.items()}
        self._sequence = {shelf: 0 for shelf in frames}

    @property
    def shelf_ids(self):
        return tuple(self._frames)

    def latest_sequence(self, shelf_id: str) -> int:
        return 0

    def latest_after(self, shelf_id: str, frame_seq: int, *, timeout_seconds: float):
        if not self._frames[shelf_id]:
            return None
        self._sequence[shelf_id] += 1
        return CapturedFrame(self._sequence[shelf_id], time.monotonic(), self._frames[shelf_id].popleft())


class FakeEngine:
    def __init__(self, predictions: dict[str, list[ModelDetection]]) -> None:
        self.predictions = predictions
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def infer(self, image):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(0.001)
        result = self.predictions[image]
        with self.lock:
            self.active -= 1
        return result

    def close(self):
        pass


@pytest.mark.parametrize("purpose", ["interaction", "baseline", "final"])
def test_three_frame_count_voting_is_stable(purpose) -> None:
    cameras = FakeCameraManager({"shelf_1": ["a", "b", "c"]})
    engine = FakeEngine(
        {
            "a": [ModelDetection("pocky", 0.9)],
            "b": [ModelDetection("pocky", 0.95)],
            "c": [ModelDetection("nabati", 0.91)],
        }
    )
    worker = InferenceWorker(
        cameras=cameras,
        catalog=CATALOG,
        shelves=SHELVES,
        engine_factory=Mock(return_value=engine),
    )
    worker.start()
    try:
        result = worker.submit("shelf_1", purpose=purpose, frame_count=3).result(timeout=2)
    finally:
        worker.stop()
    assert result.valid is True
    assert result.counts["pocky_strawberry_38g"] == 1
    assert result.counts["nabati_cheese_50g"] == 0


@pytest.mark.parametrize("frames", [1, 2])
def test_simultaneous_shelf_jobs_share_one_inference_worker(frames) -> None:
    cameras = FakeCameraManager({"shelf_1": ["p1", "p2"], "shelf_2": ["s1", "s2"]})
    engine = FakeEngine(
        {
            "p1": [ModelDetection("pocky", 0.9)],
            "p2": [ModelDetection("pocky", 0.9)],
            "s1": [ModelDetection("pepsi", 0.9)],
            "s2": [ModelDetection("pepsi", 0.9)],
        }
    )
    worker = InferenceWorker(
        cameras=cameras,
        catalog=CATALOG,
        shelves=SHELVES,
        engine_factory=Mock(return_value=engine),
    )
    worker.start()
    try:
        first = worker.submit("shelf_1", purpose="interaction", frame_count=frames)
        second = worker.submit("shelf_2", purpose="interaction", frame_count=frames)
        assert first.result(timeout=2).valid
        assert second.result(timeout=2).valid
    finally:
        worker.stop()
    assert engine.max_active == 1
    # Both shelves and every frame share the same startup-loaded model.
    worker._engine_factory.assert_called_once()
    assert worker.processed_shelves == ["shelf_1", "shelf_2"]


def test_final_inventory_reconciliation_corrects_missed_pickup(tmp_path) -> None:
    ledger = EventLedger(tmp_path / "ledger.db")
    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=TempCartReducer(CATALOG)
    )
    processor.start_session("session-1")
    # Force the unmatched weight to expire into durable unresolved evidence.
    fusion_engine = processor._fusion
    fusion_engine.ingest_weight(event("shelf_1", -54.0))
    processor.expire(23.0)

    reconciler = FinalInventoryReconciler(CATALOG, SHELVES)
    results = reconciler.reconcile(
        session_id="session-1",
        baseline={
            "shelf_1": inventory("shelf_1", {"pocky_strawberry_38g": 3}),
            "shelf_2": inventory("shelf_2", {"pepsi_can_330ml": 2}),
        },
        final={
            "shelf_1": inventory("shelf_1", {"pocky_strawberry_38g": 2}),
            "shelf_2": inventory("shelf_2", {"pepsi_can_330ml": 2}),
        },
        ledger_results=processor.session_results(),
    )
    committed = processor.commit_reconciliation(results)
    assert committed[0].status == FusionStatus.CONFIRMED
    assert committed[0].sku_id == "pocky_strawberry_38g"
    assert processor.cart.quantity_of("pocky_strawberry_38g") == 1
    assert processor.cart.uncertain_events == 0


def test_restart_recovers_baseline_cart_and_pending_backend_replay(tmp_path) -> None:
    ledger = EventLedger(tmp_path / "ledger.db")
    baseline = {
        "shelf_1": inventory("shelf_1", {"pocky_strawberry_38g": 3}).to_dict(),
        "shelf_2": inventory("shelf_2", {"pepsi_can_330ml": 2}).to_dict(),
    }
    ledger.save_vision_state(
        "session-1", status="active", baseline=baseline, current=baseline
    )
    sent: list[str] = []
    processor = EdgeEventProcessor(
        fusion=fusion(),
        ledger=ledger,
        reducer=TempCartReducer(CATALOG),
        on_confirmed=lambda session_id, result: False,
    )
    processor.start_session("session-1")
    weight = event("shelf_1", -54.0)
    candidate = VisionCandidate(
        "pickup", EventAction.PICKUP, 0, "pocky", 0.95,
        "shelf_1", None, ("shelf_1",), 20.0, 1,
    )
    processor.handle_weight(weight)
    committed = processor.handle_vision(candidate)
    assert len(committed) == 1 and committed[0].status == FusionStatus.CONFIRMED

    recovered_vision = coordinator(tmp_path, {})
    assert recovered_vision.start_session("session-1") is True
    restarted = EdgeEventProcessor(
        fusion=fusion(),
        ledger=ledger,
        reducer=TempCartReducer(CATALOG),
        on_confirmed=lambda session_id, result: sent.append(result.event_id) or True,
    )
    cart = restarted.start_session("session-1")
    assert cart.quantity_of("pocky_strawberry_38g") == 1
    assert sent


def test_restart_recovers_persisted_door_close_phase(tmp_path) -> None:
    vision = coordinator(tmp_path, baseline_responses())
    capture_baseline(vision)
    vision.mark_door_closed()

    recovered = coordinator(tmp_path, {})
    assert recovered.start_session("session-1") is True
    assert recovered.state is not None
    assert recovered.state.status == "door_closed"


def test_unresolved_final_reconciliation_blocks_checkout(tmp_path) -> None:
    ledger = EventLedger(tmp_path / "ledger.db")
    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=TempCartReducer(CATALOG)
    )
    processor.start_session("session-1")
    results = FinalInventoryReconciler(CATALOG, SHELVES).reconcile(
        session_id="session-1",
        baseline={
            "shelf_1": inventory("shelf_1", {"pocky_strawberry_38g": 3}),
            "shelf_2": inventory("shelf_2", {"pepsi_can_330ml": 2}),
        },
        final={
            "shelf_1": inventory("shelf_1", {"pocky_strawberry_38g": 2}),
            "shelf_2": inventory("shelf_2", {"pepsi_can_330ml": 2}),
        },
        ledger_results=[],
    )
    processor.commit_reconciliation(results)
    assert processor.cart.uncertain_events == 1

    controller = SessionController.__new__(SessionController)
    controller._settings = SimpleNamespace(
        block_finalize_on_uncertain=True,
        session_finalize_delay_seconds=0.0,
    )
    controller._shelf_vision = None
    controller._cart = processor.cart
    controller._hardware = HardwareStatus("CAB-1", "PI-1")
    controller._sessions = SessionContextStore()
    controller._sessions.start(
        SessionContext(
            "session-1", "S1", "cabinet-1", "CAB-1", None, "pending_checkout",
            door_closed_at=time_to_datetime(),
        )
    )
    controller._finalize_review_logged_for = None
    controller._telemetry = SimpleNamespace(push_if_needed=lambda **kwargs: None)
    controller._send_device_event = lambda *args, **kwargs: True
    controller._backend = SimpleNamespace(
        finalize_cart=lambda **kwargs: (_ for _ in ()).throw(AssertionError("must block"))
    )
    controller._maybe_finalize_session(force=True)
    assert controller.hardware_status.sync_state == "review_required"


def time_to_datetime():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


@pytest.mark.parametrize(
    "configured,expected",
    [(None, ("shelf_1", "shelf_2")), ("shelf_1", ("shelf_1",)),
     (" shelf_1 , shelf_2 ", ("shelf_1", "shelf_2")), ("shelf_2", ("shelf_2",))],
)
def test_active_shelves_configuration(monkeypatch, tmp_path, configured, expected):
    monkeypatch.delenv("ACTIVE_SHELVES", raising=False)
    if configured is not None:
        monkeypatch.setenv("ACTIVE_SHELVES", configured)
    assert load_settings(str(tmp_path / "absent.env")).active_shelves == expected


@pytest.mark.parametrize("configured", ["", "shelf_3", "shelf_1,shelf_1", "shelf_1,", ","])
def test_invalid_active_shelves_fail_closed(monkeypatch, tmp_path, configured):
    monkeypatch.setenv("ACTIVE_SHELVES", configured)
    with pytest.raises(ValueError, match="ACTIVE_SHELVES"):
        load_settings(str(tmp_path / "absent.env"))


def test_single_shelf_does_not_construct_inactive_camera(monkeypatch, tmp_path):
    # Both backend and gateway have an app module; load the gateway entrypoint
    # explicitly so the repository-wide test suite cannot select backend.app.
    spec = importlib.util.spec_from_file_location(
        "gateway_app", Path(__file__).resolve().parents[1] / "app.py"
    )
    gateway_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway_app)
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1")
    monkeypatch.setenv("SHELF_1_CAMERA_TYPE", "picamera2")
    settings = load_settings(str(tmp_path / "absent.env"))
    created = []
    monkeypatch.setattr(
        gateway_app, "Picamera2FrameSource",
        lambda camera_id, *, shelf_id: created.append((camera_id, shelf_id)) or object(),
    )
    def forbidden_usb(*args, **kwargs):
        pytest.fail("Inactive USB camera must not be constructed")
    monkeypatch.setattr(gateway_app, "UsbCameraFrameSource", forbidden_usb)
    manager = gateway_app.build_camera_manager(settings)
    assert manager.shelf_ids == ("shelf_1",)
    assert created == [(0, "shelf_1")]


@pytest.mark.parametrize("active_shelves,types,expected", [
    ("shelf_1", ("usb", "unsupported"), [("usb", "/dev/video4", "shelf_1")]),
    ("shelf_2", ("unsupported", "picamera2"), [("picamera2", 6, "shelf_2")]),
    ("shelf_1,shelf_2", ("usb", "picamera2"),
     [("usb", "/dev/video4", "shelf_1"), ("picamera2", 6, "shelf_2")]),
    ("shelf_1,shelf_2", ("picamera2", "usb"),
     [("picamera2", 5, "shelf_1"), ("usb", "/dev/video5", "shelf_2")]),
    ("shelf_1,shelf_2", ("usb", "usb"),
     [("usb", "/dev/video4", "shelf_1"), ("usb", "/dev/video5", "shelf_2")]),
    ("shelf_1,shelf_2", ("picamera2", "picamera2"),
     [("picamera2", 5, "shelf_1"), ("picamera2", 6, "shelf_2")]),
    ("shelf_1,shelf_2", ("v4l2", "csi"),
     [("usb", "/dev/video4", "shelf_1"), ("picamera2", 6, "shelf_2")]),
])
def test_camera_type_selects_source_independently_of_shelf_id(
    monkeypatch, tmp_path, active_shelves, types, expected,
):
    spec = importlib.util.spec_from_file_location(
        "gateway_app", Path(__file__).resolve().parents[1] / "app.py"
    )
    gateway_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway_app)
    monkeypatch.setenv("ACTIVE_SHELVES", active_shelves)
    for number, camera_type in enumerate(types, start=1):
        monkeypatch.setenv(f"SHELF_{number}_CAMERA_TYPE", camera_type)
        monkeypatch.setenv(f"SHELF_{number}_CAMERA_ID", str(number + 4))
        monkeypatch.setenv(f"SHELF_{number}_CAMERA_SOURCE", f"/dev/video{number + 3}")
    settings = load_settings(str(tmp_path / "absent.env"))
    created = []
    def picamera(camera_id, *, shelf_id):
        created.append(("picamera2", camera_id, shelf_id))
        return object()
    def usb(source, *, shelf_id, width, height, fps):
        assert (width, height, fps) == (320, 240, 30)
        created.append(("usb", source, shelf_id))
        return object()
    monkeypatch.setattr(gateway_app, "Picamera2FrameSource", picamera)
    monkeypatch.setattr(gateway_app, "UsbCameraFrameSource", usb)
    manager = gateway_app.build_camera_manager(settings)
    assert manager.shelf_ids == tuple(active_shelves.split(","))
    assert created == expected


@pytest.mark.parametrize("shelf_id", ["shelf_1", "shelf_2"])
def test_unsupported_active_camera_type_fails_startup(monkeypatch, tmp_path, shelf_id):
    spec = importlib.util.spec_from_file_location(
        "gateway_app", Path(__file__).resolve().parents[1] / "app.py"
    )
    gateway_app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway_app)
    monkeypatch.setenv("ACTIVE_SHELVES", shelf_id)
    monkeypatch.setenv(f"{shelf_id.upper()}_CAMERA_TYPE", "unsupported")
    settings = load_settings(str(tmp_path / "absent.env"))
    with pytest.raises(RuntimeError, match=f"{shelf_id.upper()}_CAMERA_TYPE"):
        gateway_app.build_camera_manager(settings)


@pytest.mark.parametrize("final_valid", [True, False])
def test_single_shelf_session_baseline_pickup_recovery_and_checkout(monkeypatch, tmp_path, caplog, final_valid):
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1")
    settings = load_settings(str(tmp_path / "absent.env"))
    responses = {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
        ("interaction", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 2})],
        ("final", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 2}, valid=final_valid)],
    }
    vision = coordinator(tmp_path, responses, active_shelves=settings.active_shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    delivered = []
    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=TempCartReducer(CATALOG),
        on_confirmed=lambda session_id, result: delivered.append(result) or True,
    )
    detector = WeightEventDetector(WeightEventDetectorConfig(
        stable_window_size=2, settling_time_ms=0, cooldown_ms=0,
    ))
    commands, events, finalizations = [], [], []
    backend = SimpleNamespace(
        send_device_event=lambda **kwargs: events.append(kwargs) or True,
        send_hardware_status=lambda *args: True,
        send_weight_telemetry=lambda *args: True,
        send_temp_cart_snapshot=lambda **kwargs: True,
        finalize_cart=lambda **kwargs: finalizations.append(kwargs) or {"ok": True},
    )
    controller = SessionController(
        settings=settings,
        bridge=SimpleNamespace(send_command=lambda command, **kwargs: commands.append(command) or True),
        backend=backend, catalog=CATALOG, edge_event_processor=processor,
        weight_event_detector=detector, shelf_vision=vision,
        final_reconciler=FinalInventoryReconciler(CATALOG, SHELVES),
    )
    controller._start_session_from_pending(SessionContext(
        "session-1", "S1", "cabinet-1", "CAB-1", None, "authorized",
    ))
    assert commands == ["WEIGHT_SNAPSHOT"]
    assert controller.request_unlock() is False
    now = time.monotonic()
    responses[("interaction", "shelf_1")][0] = replace(
        responses[("interaction", "shelf_1")][0],
        captured_at_monotonic=now + .5, frame_captured_at_monotonic=now + .5,
    )
    controller._handle_weight(500, timestamp_monotonic=now)
    controller._handle_weight(500, timestamp_monotonic=now + 0.1)
    controller._advance_vision_workflow()
    assert commands == ["WEIGHT_SNAPSHOT", "UNLOCK"]
    caplog.set_level("INFO")
    controller._handle_door("closed")
    controller._handle_lock("locked")
    controller._advance_vision_workflow()
    controller._maybe_finalize_session(force=True)
    assert controller.session is not None
    assert controller.session.door_closed_at is None
    assert controller.session.door_opened_at is None
    assert vision.state.status == "active"
    assert finalizations == []
    assert not any(item["event_type"] == "door_closed" for item in events)
    assert "DOOR_CLOSE_IGNORED_BEFORE_OPEN session=session-1" in caplog.text
    controller._handle_door("open")
    assert controller.session.door_opened_at is not None
    assert vision.state.status == "door_open"
    assert not detector.is_stable("shelf_2")
    controller._handle_weight(345, shelf_id="shelf_2")
    assert "shelf_2" not in controller._latest_shelf_weights
    vision.submit_weight_event(event("shelf_2", -345))
    assert not vision.has_pending_interactions
    for ordinal in range(3):
        # A single calibrated Pocky pickup changes the 500 g fixture to 446 g.
        controller._handle_weight(446, timestamp_monotonic=now + 0.2 + ordinal * 0.1)
    controller._advance_vision_workflow()
    assert processor.cart.quantity_of("pocky_strawberry_38g") == 1
    assert len(delivered) == 1
    restored = coordinator(tmp_path, {}, active_shelves=("shelf_1",))
    assert restored.start_session("session-1")
    assert set(restored.state.baseline) == {"shelf_1"}
    rebuilt = EdgeEventProcessor(fusion=fusion(), ledger=ledger, reducer=TempCartReducer(CATALOG))
    assert rebuilt.start_session("session-1").total_quantity == 1
    controller._handle_door("closed")
    assert not any(item["event_type"] == "door_closed" for item in events)
    assert controller.hardware_status.sync_state == "finalizing"
    assert controller.hardware_status.sync_message == "Checking cart..."
    assert finalizations == []
    assert "FINAL_RECONCILIATION_STARTED" in caplog.text
    controller._advance_vision_workflow()
    controller._advance_vision_workflow()
    assert vision.state.status == "reconciled"
    assert "FINAL_RECONCILIATION_COMPLETED" in caplog.text
    assert set(vision.state.final) == {"shelf_1"}
    controller._maybe_finalize_session(force=True)
    if not final_valid:
        assert finalizations == []
        assert controller.hardware_status.sync_state == "review_required"
        assert controller.session is not None
        return
    assert finalizations[0]["payload"]["items"] == [
        {"sku": "pocky_strawberry_38g", "quantity": 1}
    ]
    assert controller.session is None


def test_single_shelf_invalid_baseline_still_blocks_unlock(tmp_path):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {}, valid=False)],
    }, active_shelves=("shelf_1",))
    vision.start_session("session-1")
    vision.request_baseline()
    assert vision.poll_baseline() is False
    assert not vision.state.baseline_valid
    controller = SessionController.__new__(SessionController)
    controller._shelf_vision = vision
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext(
        "session-1", "S1", "cabinet-1", "CAB-1", None, "authorized",
    ))
    controller._bridge = SimpleNamespace(
        send_command=lambda command: pytest.fail("Invalid baseline must block unlock")
    )
    assert controller.request_unlock() is False


def test_recovery_rejects_changed_active_shelves(tmp_path):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",))
    capture_baseline(vision)
    with pytest.raises(RuntimeError, match="ACTIVE_SHELVES differs"):
        coordinator(tmp_path, {}).start_session("session-1")


def test_single_shelf_restart_requeues_pending_final_inventory(tmp_path):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
        ("final", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",))
    capture_baseline(vision)
    vision.mark_door_closed()
    vision.request_final_inventory()
    restored = coordinator(tmp_path, {
        ("final", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",))
    assert restored.start_session("session-1")
    assert restored.state.status == "door_closed"
    assert restored.request_final_inventory()
    assert set(restored.poll_final_inventory()) == {"shelf_1"}


@pytest.mark.parametrize("observed_open", [False, True])
def test_recovered_session_requires_its_persisted_real_door_open(tmp_path, observed_open):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",))
    capture_baseline(vision)
    if observed_open:
        vision.mark_door_opened()

    recovered_vision = coordinator(tmp_path, {}, active_shelves=("shelf_1",))
    controller = SessionController.__new__(SessionController)
    controller._sessions = SessionContextStore()
    controller._hardware = HardwareStatus("CAB-1", "PI-1")
    controller._cart = TempCart()
    controller._edge_event_processor = None
    controller._weight_event_detector = None
    controller._shelf_vision = recovered_vision
    controller._backend = SimpleNamespace(get_active_session=lambda: SessionContext(
        "session-1", "S1", "cabinet-1", "CAB-1", None, "shopping",
    ))
    controller._send_device_event = Mock(return_value=True)
    controller._telemetry = Mock()
    controller._recover_active_session()
    assert (controller.session.door_opened_at is not None) is observed_open

    controller._handle_door("closed")
    assert (controller.session.door_closed_at is not None) is observed_open
    assert recovered_vision.state.status == ("door_closed" if observed_open else "active")


def test_force_finalize_cannot_invent_a_physical_close(tmp_path):
    vision = coordinator(tmp_path, {
        ("baseline", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
        ("final", "shelf_1"): [inventory("shelf_1", {"pocky_strawberry_38g": 3})],
    }, active_shelves=("shelf_1",))
    capture_baseline(vision)
    controller = SessionController.__new__(SessionController)
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext(
        "session-1", "S1", "cabinet-1", "CAB-1", None, "shopping",
    ))
    controller._shelf_vision = vision
    controller._pending_baseline_unlock = None
    controller._edge_event_processor = None
    controller._weight_event_detector = SimpleNamespace(is_stable=lambda shelf: True)
    controller._maybe_finalize_session = Mock()
    controller.force_finalize()
    assert controller.session.door_opened_at is None
    assert controller.session.door_closed_at is None
    assert vision.state.status == "active"
    controller._maybe_finalize_session.assert_not_called()
