from __future__ import annotations

import json
import threading
import time
from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from backend_client import BackendClient
from backend_event_sync import BackendEventSync
from config import load_settings
from durable_queue import DurableQueue
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import EventAction, FusionStatus, HardwareStatus, SessionContext, ShelfInventory, VisionCandidate, WeightEvent
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_shelf_configuration as load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from shelf_vision import ShelfVisionState
from session_context import SessionContextStore
from telemetry_service import TelemetryService
from temp_cart import TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


MILO = "milo_180ml"
PEPSI = "pepsi_can_330ml"


def inventory(shelf, milo=4, *, sequence=1):
    return ShelfInventory(
        shelf_id=shelf, counts={MILO: milo, PEPSI: 2} if shelf == "shelf_2" else {},
        confidences={MILO: .952, PEPSI: .91} if shelf == "shelf_2" else {},
        captured_at_monotonic=time.monotonic(), frame_sequences=(sequence,), valid=True,
    )


class DeferredWorker:
    def __init__(self):
        self.jobs = []

    def submit(self, shelf_id, *, purpose, frame_count):
        future = Future()
        self.jobs.append((shelf_id, purpose, frame_count, future))
        if purpose == "baseline":
            future.set_result(inventory(shelf_id))
        return future


@pytest.mark.parametrize("active_shelves", [("shelf_2",), ("shelf_1", "shelf_2")])
@pytest.mark.parametrize("burst_frames", [1, 3])
def test_milo_pickup_and_return_sync_before_door_close(tmp_path, caplog, active_shelves, burst_frames):
    caplog.set_level("INFO")
    settings = replace(
        load_settings(str(tmp_path / "absent.env")), background_sync_enabled=True,
        active_shelves=active_shelves, cabinet_id="cabinet-1",
        weight_stability_resample_seconds=100,
    )
    shelves = load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    queued = []
    backend = SimpleNamespace(
        send_device_event=lambda **kw: queued.append(("device", kw)) or True,
        send_product_event=lambda **kw: queued.append(("product", kw)) or True,
        send_temp_cart_snapshot=lambda **kw: queued.append(("cart", kw["payload"])) or True,
        send_hardware_status=lambda *args: True,
        send_weight_telemetry=lambda *args: True,
    )
    wakes = []
    processor = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=ledger, reducer=TempCartReducer(catalog),
        on_confirmed=lambda session_id, result: backend.send_product_event(session_id=session_id, result=result),
    )
    worker = DeferredWorker()
    stock = {
        shelf: {sku: (4 if sku == MILO else 2 if sku == PEPSI else 0)
                for sku in shelves.expected_skus(shelf)}
        for shelf in active_shelves
    }
    def backend_inventory():
        future = Future()
        future.set_result(stock)
        return future
    vision = ShelfVisionCoordinator(
        worker=worker, ledger=ledger, shelves=shelves, burst_frames=burst_frames,
        baseline_frames=3, final_frames=3, active_shelves=active_shelves,
        inventory_provider=backend_inventory,
    )
    detector = WeightEventDetector(WeightEventDetectorConfig(
        stable_window_size=2, settling_time_ms=0, cooldown_ms=0,
    ))
    commands = []
    controller = SessionController(
        settings=settings, catalog=catalog, backend=backend,
        bridge=SimpleNamespace(send_command=lambda cmd, **kwargs: commands.append(cmd) or True, read_line=lambda: None),
        edge_event_processor=processor, weight_event_detector=detector, shelf_vision=vision,
        wake_backend_sync=lambda: wakes.append(queued[-1]),
    )
    controller._check_pending_unlock = lambda: None
    controller._handle_heartbeat = lambda: None
    controller._start_session_from_pending(SessionContext(
        "session-1", "S1", "cabinet-1", "CAB-1", None, "authorized",
    ))
    now = time.monotonic()
    for shelf in active_shelves:
        for offset in (0, .01):
            controller._handle_weight(1500, shelf_id=shelf, timestamp_monotonic=now + offset)
    controller.poll_once()
    assert commands == ["WEIGHT_SNAPSHOT", "UNLOCK"]
    assert all(job[2] == 3 for job in worker.jobs if job[1] == "baseline")
    assert vision.state.baseline["shelf_2"].counts == {MILO: 4, PEPSI: 2}
    controller._handle_door("open")
    queued.clear()
    for milo, weight, action, sequence in [(3, 1310, "PICKUP", 2), (4, 1500, "RETURN", 3)]:
        for offset in (.02, .03, .04):
            controller._handle_weight(weight, shelf_id="shelf_2", timestamp_monotonic=now + offset)
        shelf, purpose, frames, pending = worker.jobs[-1]
        assert (shelf, purpose, frames) == ("shelf_2", "interaction", burst_frames)
        # Neither the weight by itself nor polling an unfinished burst mutates cart.
        before = processor.cart.total_quantity
        controller.poll_once()
        assert processor.cart.total_quantity == before
        weight_event = processor._fusion._weights[-1]
        pending.set_result(replace(inventory("shelf_2", milo, sequence=sequence),
                                   frame_captured_at_monotonic=now + .05, captured_at_monotonic=now + .05))
        controller.poll_once()
        expected = 1 if action == "PICKUP" else 0
        assert processor.cart.quantity_of(MILO) == expected
        assert controller._cart is processor.cart
        assert wakes[-1][0] == "cart"
        assert wakes[-1][1]["total_quantity"] == expected
        assert wakes[-1][1]["items"] == ([{"sku": MILO, "quantity": 1}] if expected else [])
        result = [value["result"] for kind, value in queued if kind == "product"][-1]
        assert result.status == FusionStatus.CONFIRMED
        assert result.action.value == action
        assert result.weight_delta_g == (-190 if expected else 190)
        assert controller.session.door_closed_at is None
        assert vision.state.status == "door_open"
        # Repeated evidence cannot create another burst, mutation or pending
        # unmatched evidence that would subsequently block checkout.
        job_count, wake_count = len(worker.jobs), len(wakes)
        candidate_id = result.evidence["vision_candidate_id"]
        assert candidate_id in processor._fusion._seen_vision_ids
        vision.submit_weight_event(weight_event)
        assert processor.handle_weight(weight_event) == []
        assert processor.expire(time.monotonic() + 100) == []
        controller.poll_once()
        assert len(worker.jobs) == job_count
        assert len(wakes) == wake_count
        assert processor.cart.quantity_of(MILO) == expected
        now += .1
    assert [payload["total_quantity"] for kind, payload in queued if kind == "cart"] == [1, 0]
    assert len(ledger.list_session("session-1")) == 2
    recovered = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=EventLedger(tmp_path / "ledger.db"), reducer=TempCartReducer(catalog),
    )
    assert recovered.start_session("session-1").total_quantity == 0
    assert recovered.handle_weight(weight_event) == []
    assert recovered.expire(time.monotonic() + 100) == []
    restored_vision = ShelfVisionCoordinator(
        worker=worker, ledger=EventLedger(tmp_path / "ledger.db"), shelves=shelves,
        burst_frames=3, baseline_frames=3, final_frames=3, active_shelves=active_shelves,
    )
    assert restored_vision.start_session("session-1")
    restored_vision.submit_weight_event(weight_event)
    assert not restored_vision.has_pending_interactions
    for marker in ("INTERACTION_BURST_SUBMITTED", "INTERACTION_BURST_RESULT", "VISION_CANDIDATE",
                   "FUSION status=CONFIRMED", "TEMP_CART_LOCAL_UPDATED", "TEMP_CART_SYNC_QUEUED"):
        assert marker in caplog.text


@pytest.mark.parametrize("delta,expected_status,quantity", [
    (-190, FusionStatus.CONFIRMED, 1), (-345, FusionStatus.UNRESOLVED, 0),
])
def test_single_frame_candidate_cannot_bypass_weight_evidence_or_tolerance(
    tmp_path, delta, expected_status, quantity,
):
    shelves = load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    worker = DeferredWorker()
    def backend_inventory():
        future = Future()
        future.set_result({"shelf_2": {MILO: 4, PEPSI: 2}})
        return future
    vision = ShelfVisionCoordinator(
        worker=worker, ledger=ledger, shelves=shelves, burst_frames=1,
        baseline_frames=3, final_frames=3, active_shelves=("shelf_2",),
        inventory_provider=backend_inventory,
    )
    vision.start_session("session-1")
    assert vision.request_baseline()
    assert vision.poll_baseline()
    weight = WeightEvent(
        event_id="weight-1", shelf_id="shelf_2", before_weight_g=1500,
        after_weight_g=1500 + delta, delta_weight_g=delta,
        timestamp_monotonic=time.monotonic(), sample_count=5,
    )
    vision.submit_weight_event(weight)
    assert worker.jobs[-1][2] == 1
    worker.jobs[-1][3].set_result(inventory("shelf_2", 3, sequence=2))
    candidates = vision.poll_interactions()
    if not candidates:
        assert worker.jobs[-1][1:3] == ("interaction_retry", 2)
        worker.jobs[-1][3].set_result(replace(inventory("shelf_2", 3, sequence=3), frame_sequences=(3, 4)))
        candidates = vision.poll_interactions()
    candidate, = candidates
    assert candidate.sku_id == MILO
    processor = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=ledger, reducer=TempCartReducer(catalog),
    )
    processor.start_session("session-1")
    assert processor.handle_vision(candidate) == []
    assert processor.cart.total_quantity == 0  # Vision alone cannot mutate.
    result, = processor.handle_weight(weight)
    assert result.status == expected_status
    assert processor.cart.quantity_of(MILO) == quantity
    assert processor.handle_vision(candidate) == []
    assert processor.handle_weight(weight) == []
    assert processor.cart.quantity_of(MILO) == quantity


def test_backend_worker_wake_sends_durable_cart_without_poll_interval(tmp_path):
    settings = replace(
        load_settings(str(tmp_path / "absent.env")), background_sync_enabled=True,
        cabinet_id="cabinet-1", queue_retry_delay_seconds=0,
    )
    requests = []
    sent = threading.Event()
    def handler(request):
        assert threading.current_thread().name == "backend-telemetry-sync"
        requests.append(json.loads(request.content))
        sent.set()
        return httpx.Response(200, json={"ok": True})
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        queue = DurableQueue(tmp_path / "queue.db")
        backend = BackendClient(settings, client=http, queue=queue)
        initial_drain = threading.Event()
        original_sync = backend.sync_pending_queue
        def sync(*, lane=None):
            count = original_sync(lane=lane)
            initial_drain.set()
            return count
        backend.sync_pending_queue = sync
        sync_worker = BackendEventSync(backend, interval_seconds=3600)
        sync_worker.start()
        try:
            assert initial_drain.wait(2)
            payload = {"session_id": "session-1", "snapshot_version": "live-1", "total_quantity": 1,
                       "items": [{"sku": MILO, "quantity": 1}]}
            assert backend.send_temp_cart_snapshot(session_id="session-1", payload=payload)
            assert requests == []  # enqueue never performs inline HTTP
            sync_worker.wake()
            assert sent.wait(2)
            assert requests == [payload]
            assert backend.send_temp_cart_snapshot(session_id="session-1", payload=payload)
            sync_worker.wake()
        finally:
            sync_worker.stop()
        assert requests == [payload]
        assert queue.get_latest_by_idempotency_key("temp-cart:session-1:live-1").status == "sent"


def test_each_completed_burst_forces_its_own_cart_snapshot(tmp_path):
    settings = load_settings(str(tmp_path / "absent.env"))
    shelves = load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    processor = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=EventLedger(tmp_path / "ledger.db"), reducer=TempCartReducer(catalog),
    )
    cart = processor.start_session("session-1")
    candidates = []
    for index in (1, 2):
        weight = WeightEvent(
            event_id=f"weight-{index}", shelf_id="shelf_2", before_weight_g=1500,
            after_weight_g=1310, delta_weight_g=-190, timestamp_monotonic=float(index), sample_count=5,
        )
        processor.handle_weight(weight)
        candidates.append(VisionCandidate(
            candidate_id=f"vision-{index}", action=EventAction.PICKUP, track_id=index,
            sku_id=MILO, stable_label_confidence=.95, source_shelf="shelf_2", destination_shelf=None,
            trajectory=("shelf_2",), timestamp_monotonic=float(index), frame_seq=index,
            evidence={"weight_event_id": weight.event_id},
        ))
    snapshots, wakes = [], []
    backend = SimpleNamespace(
        send_hardware_status=lambda *args: True, send_weight_telemetry=lambda *args: True,
        send_temp_cart_snapshot=lambda **kw: snapshots.append(kw["payload"]) or True,
    )
    controller = SessionController.__new__(SessionController)
    controller._settings = settings
    controller._cart = cart
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext("session-1", "S1", "cabinet-1", "CAB-1", None, "shopping"))
    controller._hardware = HardwareStatus(cabinet_code="CAB-1", cabinet_id="cabinet-1", device_code="PI-1")
    controller._telemetry = TelemetryService(settings, backend)
    controller._wake_backend_sync = lambda: wakes.append(snapshots[-1]["total_quantity"])
    controller._pending_baseline_unlock = None
    controller._edge_event_processor = processor
    controller._shelf_vision = SimpleNamespace(
        state=ShelfVisionState(session_id="session-1"), poll_interactions=lambda: candidates,
    )
    controller._advance_vision_workflow()
    assert [snapshot["total_quantity"] for snapshot in snapshots] == [1, 2]
    assert wakes == [1, 2]
    assert processor.cart.quantity_of(MILO) == 2


def test_wake_during_http_is_not_lost():
    entered, release, drained_again = threading.Event(), threading.Event(), threading.Event()
    calls = 0
    def sync():
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            assert release.wait(2)
        else:
            drained_again.set()
    worker = BackendEventSync(SimpleNamespace(sync_pending_queue=sync), interval_seconds=3600)
    worker.start()
    try:
        assert entered.wait(2)
        worker.wake()
        release.set()
        assert drained_again.wait(2)
    finally:
        release.set()
        worker.stop()
