from __future__ import annotations

import json
import time
from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from final_reconciliation import FinalInventoryReconciler
from inference_scheduler import InferenceWorker, ModelDetection
from camera_pipeline import CapturedFrame
from models import EventAction, FusionStatus, PlacementStatus, ShelfInventory, WeightEvent
from models import HardwareStatus, SessionContext
from product_catalog import ProductCatalog, load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_shelf_configuration as load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from session_controller import SessionController
from session_context import SessionContextStore
from telemetry_service import TelemetryService


MILO = "milo_180ml"
PEPSI = "pepsi_can_330ml"
POCKY = "pocky_strawberry_38g"
NABATI = "nabati_cheese_50g"


def inventory(shelf, counts, *, confidences=None, sequences=(1,), valid=True):
    return ShelfInventory(
        shelf_id=shelf, counts=counts,
        confidences=confidences if confidences is not None else {sku: .95 for sku, qty in counts.items() if qty},
        captured_at_monotonic=time.monotonic(), frame_sequences=sequences, valid=valid,
        invalid_reason=None if valid else "unstable_counts",
    )


class DeferredWorker:
    def __init__(self):
        self.jobs = []

    def submit(self, shelf, *, purpose, frame_count):
        future = Future()
        self.jobs.append((shelf, purpose, frame_count, future))
        return future


class Harness:
    def __init__(self, tmp_path, *, baseline=None, sender=None, max_items=4):
        self.shelves = load_default_shelf_configuration()
        # Exercise the request's calibrated 190/335g, 12/20g examples without
        # changing the production catalog's existing configured tolerances.
        self.catalog = ProductCatalog([
            replace(product, calibration_mean_g=335, tolerance_grams=20) if product.sku == PEPSI else product
            for product in load_default_catalog(self.shelves).all_products()
        ])
        self.fusion = SensorFusionEngine(catalog=self.catalog, shelves=self.shelves,
                                         config=SensorFusionConfig(min_vision_confidence=.8, max_interaction_bundle_items=max_items))
        self.ledger = EventLedger(tmp_path / "ledger.db")
        self.processor = EdgeEventProcessor(fusion=self.fusion, ledger=self.ledger,
                                             reducer=TempCartReducer(self.catalog), on_confirmed=sender)
        self.processor.start_session("session-1")
        baseline = baseline or {"shelf_2": {MILO: 4, PEPSI: 2}}
        snapshots = {shelf: inventory(shelf, counts).to_dict() for shelf, counts in baseline.items()}
        self.ledger.save_vision_state("session-1", status="door_open", baseline=snapshots, current=snapshots)
        self.worker = DeferredWorker()
        self.vision = ShelfVisionCoordinator(
            worker=self.worker, ledger=self.ledger, shelves=self.shelves, fusion=self.fusion,
            burst_frames=1, baseline_frames=3, final_frames=3,
            active_shelves=tuple(baseline), retry_enabled=True, retry_frames=2,
            cart_quantity_provider=lambda sku: self.processor.cart.quantity_of(sku),
        )
        assert self.vision.start_session("session-1")
        self.event_index = 0
        self.frame_index = 1

    def submit(self, delta, *, shelf="shelf_2"):
        self.event_index += 1
        weight = WeightEvent(event_id=f"weight-{self.event_index}", shelf_id=shelf, before_weight_g=2000,
                             after_weight_g=2000 + delta, delta_weight_g=delta,
                             timestamp_monotonic=time.monotonic(), sample_count=5)
        assert self.processor.handle_weight(weight) == []
        self.vision.submit_weight_event(weight)
        assert self.worker.jobs[-1][1:3] == ("interaction", 1)
        return weight

    def complete(self, counts, *, confidences=None, valid=True):
        shelf, _, frames, future = self.worker.jobs[-1]
        sequences = tuple(range(self.frame_index + 1, self.frame_index + frames + 1))
        self.frame_index += frames
        future.set_result(inventory(shelf, counts, confidences=confidences, sequences=sequences, valid=valid))
        return self.vision.poll_interactions()

    def commit(self, candidates):
        results = []
        for candidate in candidates:
            committed = self.processor.handle_vision(candidate)
            if committed:
                self.vision.acknowledge_interaction(candidate)
            results.extend(committed)
        return results


@pytest.mark.parametrize("items", [{MILO: 1}, {PEPSI: 2}, {MILO: 1, PEPSI: 1}])
def test_one_frame_pickup_and_return_quantity_bundles(tmp_path, caplog, items):
    caplog.set_level("INFO")
    h = Harness(tmp_path)
    baseline = {MILO: 4, PEPSI: 2}
    expected = sum((190 if sku == MILO else 335) * qty for sku, qty in items.items())
    tolerance = sum((12 if sku == MILO else 20) * qty for sku, qty in items.items())
    after = {sku: quantity - items.get(sku, 0) for sku, quantity in baseline.items()}
    weight = h.submit(-expected)
    candidates = h.complete(after)
    assert len(h.worker.jobs) == 1  # Normal success never submits retry inference.
    assert candidates[0].evidence["count_changes"] == items
    assert h.processor.cart.total_quantity == 0  # Vision does not mutate cart.
    results = h.commit(candidates)
    assert {result.sku_id: result.quantity for result in results} == items
    assert len({result.interaction_group_id for result in results}) == 1
    assert h.processor.cart.total_quantity == sum(items.values())
    for result in results:
        assert result.status == FusionStatus.CONFIRMED
        assert result.evidence["weight_event_id"] == weight.event_id
        assert result.evidence["bundle_items"] == items
        assert result.evidence["actual_aggregate_delta_g"] == -expected
        assert result.evidence["expected_aggregate_weight_g"] == expected
        assert result.evidence["aggregate_tolerance_g"] == tolerance
        assert result.evidence["previous_counts"] == baseline
        assert result.evidence["current_counts"] == after
    assert h.fusion.fuse_bundle(candidates[0], weight) == results  # Deterministic children.
    assert h.processor.handle_vision(candidates[0]) == []
    assert h.processor.handle_weight(weight) == []
    h.vision.submit_weight_event(weight)
    assert len(h.worker.jobs) == 1
    assert h.processor.cart.total_quantity == sum(items.values())
    h.submit(expected)
    returned = h.commit(h.complete(baseline))
    assert {result.sku_id: result.quantity for result in returned} == items
    assert all(result.action == EventAction.RETURN for result in returned)
    assert h.processor.cart.total_quantity == 0
    assert len(h.worker.jobs) == 2
    assert h.vision.state.status == "door_open"
    for marker in ("INTERACTION_BUNDLE_DETECTED", "BUNDLE_WEIGHT_CHECK", "FUSION_BUNDLE_CONFIRMED", "TEMP_CART_BUNDLE_UPDATED"):
        assert marker in caplog.text


@pytest.mark.parametrize("first,confidence,valid", [
    ({MILO: 4, PEPSI: 2}, None, True),  # No usable changes.
    ({MILO: 3, PEPSI: 2}, None, True),  # Partial vision, aggregate mismatch.
    ({MILO: 3, PEPSI: 3}, None, True),  # Conflicting directions.
    ({MILO: 3, PEPSI: 1}, {MILO: .95, PEPSI: .5}, True),
    ({MILO: 3, PEPSI: 1}, None, False),
])
def test_adaptive_retry_only_for_ambiguous_first_frame_then_succeeds(tmp_path, first, confidence, valid, caplog):
    caplog.set_level("INFO")
    h = Harness(tmp_path)
    h.submit(-525)
    initial = h.complete(first, confidences=confidence, valid=valid)
    if first == {MILO: 3, PEPSI: 2} and confidence is None and valid:
        results = h.commit(initial)
        assert {result.sku_id: result.quantity for result in results} == {MILO: 1, PEPSI: 1}
        assert len(h.worker.jobs) == 1  # Unique CPU completion precedes visual retry.
        return
    assert initial == []
    assert h.processor.cart.total_quantity == 0
    assert h.ledger.list_session("session-1") == []  # No premature unresolved event.
    assert h.vision.state.current["shelf_2"].counts == {MILO: 4, PEPSI: 2}
    assert h.worker.jobs[-1][1:3] == ("interaction_retry", 2)
    results = h.commit(h.complete({MILO: 3, PEPSI: 1}))
    assert {result.sku_id: result.quantity for result in results} == {MILO: 1, PEPSI: 1}
    assert h.processor.cart.total_quantity == 2
    assert len(h.worker.jobs) == 2
    assert "INTERACTION_RETRY_SUBMITTED" in caplog.text


@pytest.mark.parametrize("counts,delta,confidence,reason", [
    ({MILO: 4, PEPSI: 2}, -525, None, "no_usable_count_changes"),
    ({MILO: 3, PEPSI: 1}, -2000, None, "aggregate_weight_mismatch"),
    ({MILO: 3, PEPSI: 3}, -190, None, "mixed_direction_bundle"),
    ({MILO: 3, PEPSI: 1}, -525, {MILO: .95, PEPSI: .5}, "vision_confidence_below_threshold"),
])
def test_retry_exhaustion_emits_one_unresolved_parent_without_mutation(tmp_path, counts, delta, confidence, reason):
    h = Harness(tmp_path)
    h.submit(delta)
    assert h.complete(counts, confidences=confidence) == []
    result, = h.commit(h.complete(counts, confidences=confidence))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == reason
    assert h.processor.cart.total_quantity == 0
    assert h.processor.cart.uncertain_events == 1
    assert len(h.ledger.list_session("session-1")) == 1
    assert len(h.worker.jobs) == 2


def test_two_possible_weight_combinations_never_guess_after_retry(tmp_path):
    h = Harness(tmp_path, baseline={"shelf_1": {POCKY: 3, NABATI: 3}})
    h.submit(-50, shelf="shelf_1")  # Both Pocky and Nabati fit this weight.
    assert h.complete({POCKY: 3, NABATI: 3}) == []
    result, = h.commit(h.complete({POCKY: 3, NABATI: 3}))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.sku_id is None
    assert h.processor.cart.total_quantity == 0


def test_return_bundle_underflow_rejects_all_children_atomically(tmp_path):
    h = Harness(tmp_path)
    h.submit(-525)
    h.commit(h.complete({MILO: 3, PEPSI: 1}))
    assert h.processor.cart.total_quantity == 2
    h.submit(860)  # Milo x1 + Pepsi x2, but cart contains only Pepsi x1.
    result, = h.commit(h.complete({MILO: 4, PEPSI: 3}))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "return_quantity_exceeds_cart_quantity"
    assert h.processor.cart.quantity_of(MILO) == h.processor.cart.quantity_of(PEPSI) == 1
    assert h.processor.cart.uncertain_events == 1
    reducer = TempCartReducer(h.catalog)
    too_many = replace(h.ledger.list_session("session-1")[1].result, action=EventAction.RETURN, quantity=2)
    assert not reducer.apply_event(h.processor.cart, too_many)
    assert h.processor.cart.total_quantity == 2


def test_wrong_shelf_quantity_return_keeps_placement_evidence(tmp_path):
    h = Harness(tmp_path, baseline={"shelf_1": {POCKY: 3}, "shelf_2": {MILO: 4, PEPSI: 2}})
    h.submit(-670)
    h.commit(h.complete({MILO: 4, PEPSI: 0}))
    h.submit(670, shelf="shelf_1")
    result, = h.commit(h.complete({POCKY: 3, PEPSI: 2}))
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 2
    assert result.placement_status == PlacementStatus.WRONG_SHELF
    assert h.processor.cart.total_quantity == 0


def test_bundle_limit_is_enforced_before_cart_mutation(tmp_path):
    h = Harness(tmp_path, baseline={"shelf_2": {PEPSI: 5}})
    h.submit(-1675)
    assert h.complete({PEPSI: 0}) == []
    result, = h.commit(h.complete({PEPSI: 0}))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "interaction_bundle_limit_exceeded"
    assert h.processor.cart.total_quantity == 0


def test_ledger_commits_all_children_before_delivery_and_restart_replays_once(tmp_path):
    h = Harness(tmp_path)
    def crash_after_commit(session, result):
        assert len(h.ledger.list_session(session, status=FusionStatus.CONFIRMED)) == 2
        raise RuntimeError("simulated crash between ledger commit and outbox enqueue")
    h.processor._on_confirmed = crash_after_commit
    weight = h.submit(-525)
    candidates = h.complete({MILO: 3, PEPSI: 1})
    with pytest.raises(RuntimeError, match="simulated crash"):
        h.commit(candidates)
    queued = []
    recovered = EdgeEventProcessor(fusion=h.fusion, ledger=EventLedger(tmp_path / "ledger.db"),
                                    reducer=TempCartReducer(h.catalog),
                                    on_confirmed=lambda session, result: queued.append(result) or True)
    assert recovered.start_session("session-1").total_quantity == 2
    assert len(queued) == 2
    assert recovered.handle_weight(weight) == []
    assert recovered.handle_vision(candidates[0]) == []
    assert recovered.start_session("session-1").total_quantity == 2
    assert len(queued) == 2


@pytest.mark.parametrize("during_retry", [True, False])
def test_restart_recovers_pending_weight_or_candidate_without_losing_bundle(tmp_path, during_retry):
    h = Harness(tmp_path)
    weight = h.submit(-525)
    original = h.complete({MILO: 4, PEPSI: 2} if during_retry else {MILO: 3, PEPSI: 1})
    if during_retry:
        assert original == []
    else:
        assert original[0].evidence["count_changes"] == {MILO: 1, PEPSI: 1}
    worker = DeferredWorker()
    fusion = SensorFusionEngine(catalog=h.catalog, shelves=h.shelves, config=SensorFusionConfig())
    processor = EdgeEventProcessor(fusion=fusion, ledger=h.ledger, reducer=TempCartReducer(h.catalog))
    assert processor.start_session("session-1").total_quantity == 0
    vision = ShelfVisionCoordinator(worker=worker, ledger=h.ledger, shelves=h.shelves, fusion=fusion,
                                    burst_frames=1, baseline_frames=3, final_frames=3, active_shelves=("shelf_2",))
    assert vision.start_session("session-1")
    if during_retry:
        assert worker.jobs[0][1:3] == ("interaction_retry", 2)
        worker.jobs[0][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 1}, sequences=(5, 6)))
    else:
        assert worker.jobs == []  # The accepted evidence was already durable.
    candidate, = vision.poll_interactions()
    results = processor.handle_vision(candidate)
    assert len(results) == 2
    assert processor.cart.total_quantity == 2
    vision.acknowledge_interaction(candidate)
    assert h.ledger.load_vision_state("session-1").pending_interactions == []
    assert processor.handle_weight(weight) == []
    assert processor.start_session("session-1").total_quantity == 2
    vision.start_session("session-1")
    vision.submit_weight_event(weight)
    assert not vision.has_pending_interactions


def test_ledger_quantity_roundtrip_and_legacy_json_defaults_to_one(tmp_path):
    h = Harness(tmp_path)
    h.submit(-670)
    result, = h.commit(h.complete({MILO: 4, PEPSI: 0}))
    persisted = h.ledger.list_session("session-1")[0].result
    assert persisted == result
    assert persisted.to_dict()["quantity"] == 2
    with h.ledger._connect() as connection:
        connection.execute("UPDATE fusion_event_ledger SET evidence_json = ?", (json.dumps({"reason": "legacy"}),))
    legacy = h.ledger.list_session("session-1")[0].result
    assert legacy.quantity == 1
    assert legacy.interaction_group_id is None


@pytest.mark.parametrize("items", [{PEPSI: 2}, {MILO: 1, PEPSI: 1}])
def test_final_reconciliation_counts_confirmed_quantities_without_duplicate_corrections(tmp_path, items):
    h = Harness(tmp_path)
    baseline = dict(h.vision.state.baseline)
    delta = -sum((190 if sku == MILO else 335) * qty for sku, qty in items.items())
    after = {sku: count - items.get(sku, 0) for sku, count in baseline["shelf_2"].counts.items()}
    h.submit(delta)
    h.commit(h.complete(after))
    reconciler = FinalInventoryReconciler(h.catalog, h.shelves)
    assert reconciler.reconcile(session_id="session-1", baseline=baseline,
                                final={"shelf_2": inventory("shelf_2", after)},
                                ledger_results=h.processor.session_results()) == []
    h.submit(-delta)
    h.commit(h.complete(baseline["shelf_2"].counts))
    assert reconciler.reconcile(session_id="session-1", baseline=baseline, final=baseline,
                                ledger_results=h.processor.session_results()) == []


@pytest.mark.parametrize("items", [{PEPSI: 2}, {MILO: 1, PEPSI: 1}])
def test_final_reconciliation_can_resolve_unique_unresolved_aggregate_once(tmp_path, items):
    h = Harness(tmp_path)
    baseline = dict(h.vision.state.baseline)
    delta = -sum((190 if sku == MILO else 335) * qty for sku, qty in items.items())
    h.submit(delta)
    assert h.complete(baseline["shelf_2"].counts) == []
    h.commit(h.complete(baseline["shelf_2"].counts))
    assert h.processor.cart.uncertain_events == 1
    final = {"shelf_2": inventory("shelf_2", {sku: qty - items.get(sku, 0) for sku, qty in baseline["shelf_2"].counts.items()})}
    reconciler = FinalInventoryReconciler(h.catalog, h.shelves)
    results = reconciler.reconcile(session_id="session-1", baseline=baseline, final=final,
                                   ledger_results=h.processor.session_results())
    assert {result.sku_id: result.quantity for result in results} == items
    h.processor.commit_reconciliation(results)
    assert h.processor.cart.total_quantity == sum(items.values())
    assert h.processor.cart.uncertain_events == 0
    assert h.ledger.count(status=FusionStatus.UNRESOLVED) == 0
    assert reconciler.reconcile(session_id="session-1", baseline=baseline, final=final,
                                ledger_results=h.processor.session_results()) == []
    assert h.processor.start_session("session-1").total_quantity == sum(items.values())


def test_final_reconciliation_does_not_select_competing_weight_combinations(tmp_path):
    h = Harness(tmp_path, baseline={"shelf_1": {POCKY: 3, NABATI: 3}})
    h.submit(-50, shelf="shelf_1")
    h.complete({POCKY: 3, NABATI: 3})
    h.commit(h.complete({POCKY: 3, NABATI: 3}))
    results = FinalInventoryReconciler(h.catalog, h.shelves).reconcile(
        session_id="session-1", baseline=h.vision.state.baseline,
        final={"shelf_1": inventory("shelf_1", {POCKY: 2, NABATI: 2})},
        ledger_results=h.processor.session_results(),
    )
    assert all(result.status == FusionStatus.UNRESOLVED for result in results)
    assert h.processor.cart.total_quantity == 0
    assert h.processor.cart.uncertain_events > 0


def test_partial_network_failure_blocks_cart_snapshot_until_bundle_replay(tmp_path):
    settings = replace(load_settings(str(tmp_path / "absent.env")), cabinet_id="cabinet-1",
                       background_sync_enabled=True, queue_retry_delay_seconds=3600)
    calls = []
    online = False
    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(201 if online else 503, json={"ok": online})
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        queue = DurableQueue(tmp_path / "queue.db")
        backend = BackendClient(settings, client=http, queue=queue)
        h = Harness(tmp_path, sender=lambda session, result: backend.send_product_event(session_id=session, result=result))
        h.submit(-525)
        h.commit(h.complete({MILO: 3, PEPSI: 1}))
        snapshot = h.processor.cart.to_temp_cart_payload(session_id="session-1", snapshot_version="bundle-1")
        backend.send_temp_cart_snapshot(session_id="session-1", payload=snapshot)
        assert backend.sync_pending_queue() == 0
        assert len(calls) == 1  # No partial snapshot or later child overtakes failure.
        assert backend.sync_pending_queue() == 0  # Earlier child is retry-delayed.
        assert len(calls) == 1
        online = True
        with queue._connect() as connection:
            connection.execute("UPDATE outbox_queue SET next_attempt_at = NULL")
        assert backend.sync_pending_queue() == 3
        assert calls[-1] == snapshot
        assert calls[-1]["total_quantity"] == 2
        assert queue.count_by_status("sent") == 3


def test_two_shelf_multi_sku_jobs_still_load_exactly_one_serial_model():
    shelves = load_default_shelf_configuration()
    active = 0
    maximum = 0
    def infer(shelf):
        nonlocal active, maximum
        active += 1
        maximum = max(active, maximum)
        time.sleep(.001)
        labels = ["pocky", "nabati"] if shelf == "shelf_1" else ["milo", "pepsi", "pepsi"]
        active -= 1
        return [ModelDetection(label, .95) for label in labels]
    factory = Mock(return_value=SimpleNamespace(infer=infer, close=Mock()))
    cameras = SimpleNamespace(shelf_ids=("shelf_1", "shelf_2"), latest_sequence=lambda shelf: 0,
                              latest_after=lambda shelf, seq, **kwargs: CapturedFrame(seq + 1, time.monotonic(), shelf))
    worker = InferenceWorker(cameras=cameras, catalog=load_default_catalog(shelves), shelves=shelves, engine_factory=factory)
    worker.start()
    try:
        first = worker.submit("shelf_1", purpose="interaction", frame_count=1)
        second = worker.submit("shelf_2", purpose="interaction", frame_count=1)
        assert first.result(timeout=2).counts[POCKY] == 1
        assert second.result(timeout=2).counts[PEPSI] == 2
    finally:
        worker.stop()
    factory.assert_called_once()
    assert maximum == 1
    assert worker.processed_shelves == ["shelf_1", "shelf_2"]


@pytest.mark.parametrize("delta,items,retry_needed", [
    (-525, {MILO: 1, PEPSI: 1}, False),
    (-715, {MILO: 2, PEPSI: 1}, False),
])
def test_controller_forces_one_complete_bundle_snapshot_before_door_close(tmp_path, delta, items, retry_needed):
    snapshots, products, wakes = [], [], []
    h = Harness(tmp_path, sender=lambda session, result: products.append(result) or True)
    settings = replace(load_settings(str(tmp_path / "absent.env")), active_shelves=("shelf_2",))
    backend = SimpleNamespace(send_hardware_status=lambda *args: True, send_weight_telemetry=lambda *args: True,
                              send_temp_cart_snapshot=lambda **kw: snapshots.append(kw["payload"]) or True)
    controller = SessionController.__new__(SessionController)
    controller._settings = settings
    controller._cart = h.processor.cart
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext("session-1", "S1", "cabinet-1", "CAB-1", None, "shopping"))
    controller._hardware = HardwareStatus(cabinet_code="CAB-1", cabinet_id="cabinet-1", device_code="PI-1")
    controller._telemetry = TelemetryService(settings, backend, cart_ready=h.processor.prepare_cart_delivery)
    controller._wake_backend_sync = lambda: wakes.append(snapshots[-1])
    controller._pending_baseline_unlock = None
    controller._edge_event_processor = h.processor
    controller._shelf_vision = h.vision
    weight = h.submit(delta)
    h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 1}, sequences=(2,)))
    controller._advance_vision_workflow()
    if retry_needed:
        assert not products and not snapshots and not wakes
        assert h.worker.jobs[-1][1:3] == ("interaction_retry", 2)
        h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 1}, sequences=(3, 4)))
        controller._advance_vision_workflow()
    assert len(products) == 2
    assert len(snapshots) == len(wakes) == 1
    assert snapshots[0]["total_quantity"] == sum(items.values())
    assert {item["sku"]: item["quantity"] for item in snapshots[0]["items"]} == items
    assert controller.session.door_closed_at is None
    h.vision.submit_weight_event(weight)
    controller._advance_vision_workflow()
    assert len(snapshots) == 1


def test_cart_delivery_waits_until_all_children_have_durable_outbox_ownership(tmp_path):
    enqueued = []
    available = False
    def sender(session, result):
        if result.sku_id == PEPSI and not available:
            return False
        enqueued.append(result.event_id)
        return True
    h = Harness(tmp_path, sender=sender)
    h.submit(-525)
    h.commit(h.complete({MILO: 3, PEPSI: 1}))
    assert h.processor.cart.total_quantity == 2
    assert not h.processor.prepare_cart_delivery()
    available = True
    assert h.processor.prepare_cart_delivery()
    assert len(enqueued) == 2


@pytest.mark.parametrize("consistent", [True, False])
def test_adaptive_retry_uses_two_fresh_voting_frames_on_the_same_persistent_worker(tmp_path, consistent):
    from collections import deque
    h = Harness(tmp_path)
    frames = deque(["partial", "full-1", "full-2"])
    sequence = 0
    calls = []
    def latest_after(shelf, last, **kwargs):
        nonlocal sequence
        if not frames:
            return None
        sequence += 1
        return CapturedFrame(sequence, time.monotonic(), frames.popleft())
    def infer(frame):
        calls.append(frame)
        pepsi = 2 if frame == "partial" or (frame == "full-2" and not consistent) else 1
        return [ModelDetection("milo", .95)] * (4 if frame == "partial" else 3) + [ModelDetection("pepsi", .95)] * pepsi
    cameras = SimpleNamespace(shelf_ids=("shelf_2",), latest_sequence=lambda shelf: sequence, latest_after=latest_after)
    factory = Mock(return_value=SimpleNamespace(infer=infer, close=Mock()))
    worker = InferenceWorker(cameras=cameras, catalog=h.catalog, shelves=h.shelves, engine_factory=factory)
    h.vision._worker = worker
    worker.start()
    try:
        assert calls == []  # Startup loads the model but does not infer while idle.
        weight = WeightEvent("real-worker-weight", "shelf_2", 2000, 1475, -525, time.monotonic(), 5)
        h.processor.handle_weight(weight)
        h.vision.submit_weight_event(weight)
        candidates = []
        deadline = time.monotonic() + 2
        while not candidates and time.monotonic() < deadline:
            candidates = h.vision.poll_interactions()
            if not candidates:
                time.sleep(.001)
        assert candidates
        results = h.commit(candidates)
        assert calls == ["partial", "full-1", "full-2"]
        assert h.processor.cart.total_quantity == (2 if consistent else 0)
        assert all(result.status == (FusionStatus.CONFIRMED if consistent else FusionStatus.UNRESOLVED) for result in results)
    finally:
        worker.stop()
    factory.assert_called_once()


def test_bundle_ledger_rolls_back_every_child_if_serialization_fails(tmp_path):
    h = Harness(tmp_path)
    weight = h.submit(-525)
    candidate, = h.complete({MILO: 3, PEPSI: 1})
    first, second = h.fusion.fuse_bundle(candidate, weight)
    invalid = replace(second, evidence={"invalid": object()})
    with pytest.raises(TypeError):
        h.ledger.append_many("session-1", [first, invalid])
    assert h.ledger.list_session("session-1") == []


@pytest.mark.parametrize("configured", ["0", "33", "-1"])
def test_invalid_bundle_limits_fail_configuration(monkeypatch, tmp_path, configured):
    monkeypatch.setenv("MAX_INTERACTION_BUNDLE_ITEMS", configured)
    with pytest.raises(ValueError, match="MAX_INTERACTION_BUNDLE_ITEMS"):
        load_settings(str(tmp_path / "absent.env"))


def test_fast_path_and_retry_configuration_defaults(monkeypatch, tmp_path):
    for name in ("VISION_BURST_FRAMES", "VISION_INTERACTION_RETRY_ENABLED", "VISION_INTERACTION_RETRY_FRAMES", "MAX_INTERACTION_BUNDLE_ITEMS"):
        monkeypatch.delenv(name, raising=False)
    settings = load_settings(str(tmp_path / "absent.env"))
    assert settings.vision_burst_frames == 1
    assert settings.vision_baseline_frames == settings.vision_final_frames == 3
    assert settings.vision_interaction_retry_enabled
    assert settings.vision_interaction_retry_frames == 2
    assert settings.max_interaction_bundle_items == 4
