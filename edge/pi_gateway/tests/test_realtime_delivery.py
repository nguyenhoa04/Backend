import json
import threading
import time
from dataclasses import replace

import httpx
import pytest

from backend_client import BackendClient
from backend_event_sync import BackendEventSync
from config import load_settings
from durable_queue import DurableQueue, COMMERCE_TYPES
from models import FusionStatus, WeightEvent, WeightReading
from models import HardwareStatus, SessionContext
from session_controller import SessionController
from session_context import SessionContextStore
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig
from inference_scheduler import InferenceWorker, ModelDetection
from camera_pipeline import CapturedFrame
from types import SimpleNamespace
from unittest.mock import Mock
from edge.pi_gateway.tests.test_interaction_bundles import Harness, MILO, PEPSI, inventory


def enqueue(queue, kind, session="current", marker=None):
    return queue.enqueue(item_type=kind, endpoint="/events", payload={"marker": marker or kind},
                         session_id=session, cabinet_id="cabinet-1", device_id="PI-1")


def client(tmp_path, handler):
    settings = replace(load_settings(str(tmp_path / "absent.env")), cabinet_id="cabinet-1", background_sync_enabled=True)
    queue = DurableQueue(tmp_path / "queue.db")
    http = httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler))
    return BackendClient(settings, client=http, queue=queue), queue


def due(queue, item):
    with queue._connect() as db:
        db.execute("UPDATE outbox_queue SET next_attempt_at = '2000-01-01' WHERE id = ?", (item.id,))


def test_priority_delivers_commerce_before_snapshots_and_telemetry(tmp_path):
    sent = []
    backend, queue = client(tmp_path, lambda req: sent.append(json.loads(req.content)["marker"]) or httpx.Response(200))
    for kind in ("telemetry:weight", "telemetry:hardware_status", "telemetry:temp_cart",
                 "device_event:product_interaction", "device_event:door_closed", "device_event:cart_ready", "session:finalize_cart"):
        enqueue(queue, kind)
    assert backend.sync_pending_queue() == 7
    assert sent[:4] == list(COMMERCE_TYPES[:4])
    assert sent[4] == "telemetry:temp_cart"
    assert set(sent[5:]) == {"telemetry:weight", "telemetry:hardware_status"}


@pytest.mark.parametrize("status", [400, 401, 404, 409, 422])
def test_terminal_business_errors_are_quarantined_once_and_isolated(tmp_path, status):
    requests = []
    backend, queue = client(tmp_path, lambda req: requests.append(req) or httpx.Response(status, json={"detail": "stale session or insufficient stock"}))
    old = enqueue(queue, "device_event:product_interaction", "old")
    assert backend.sync_pending_queue() == 0
    assert queue.get_by_id(old.id).status == "dead_letter"
    assert queue.get_by_id(old.id).attempt_count == 1
    for index in range(60):
        enqueue(queue, "device_event:product_interaction", "old", f"blocked-{index}")
    current = enqueue(queue, "device_event:product_interaction", "current")
    assert queue.list_due(limit=1) == [current]  # Blocked old work cannot starve a newer session.
    backend.sync_pending_queue(limit=1)
    assert len(requests) == 2
    assert queue.get_by_id(current.id).attempt_count == 1
    backend.sync_pending_queue()
    assert len(requests) == 2


@pytest.mark.parametrize("status", [503, 429, 408, 409])
def test_transient_failures_use_fast_exponential_backoff(tmp_path, status):
    backend, queue = client(tmp_path, lambda req: httpx.Response(status, json={"detail": "Request with this Idempotency-Key is already being processed."}))
    item = enqueue(queue, "device_event:product_interaction")
    before = time.time()
    backend.sync_pending_queue()
    pending = queue.get_by_id(item.id)
    assert pending.status == "pending"
    assert .1 < pending.next_attempt_at.timestamp() - before < .6
    assert backend._retry_delay(pending) == .5
    due(queue, item)
    backend.sync_pending_queue()
    assert queue.get_by_id(item.id).attempt_count == 2
    assert backend._retry_delay(queue.get_by_id(item.id)) == 1


def test_network_error_retries_same_immutable_body_and_key(tmp_path):
    bodies, keys = [], []
    def handler(req):
        bodies.append(req.content)
        keys.append(req.headers["Idempotency-Key"])
        if len(bodies) == 1:
            raise httpx.ConnectError("offline", request=req)
        return httpx.Response(200)
    backend, queue = client(tmp_path, handler)
    h = Harness(tmp_path)
    h.submit(-190)
    result, = h.commit(h.complete({MILO: 3, PEPSI: 2}))
    backend.send_product_event(session_id="current", result=result)
    item = queue.list_due()[0]
    backend.sync_pending_queue()
    due(queue, item)
    assert backend.sync_pending_queue() == 1
    assert bodies[0] == bodies[1] and keys[0] == keys[1]
    trace = json.loads(bodies[0])["payload_json"]["evidence"]["latency_trace"]
    assert trace["weight_event_created_at_unix_ms"] <= trace["fusion_confirmed_at_unix_ms"] <= trace["outbox_queued_at_unix_ms"]


@pytest.mark.parametrize("kind", ["telemetry:weight", "telemetry:hardware_status", "telemetry:temp_cart"])
def test_coalescing_preserves_inflight_and_session_boundaries(tmp_path, kind):
    queue = DurableQueue(tmp_path / "queue.db")
    old = enqueue(queue, kind, marker="old")
    latest = enqueue(queue, kind, marker="latest")
    assert queue.get_by_id(old.id).status == "superseded"
    assert queue.claim(latest.id)
    newer = enqueue(queue, kind, marker="newer")
    other = enqueue(queue, kind, session="other")
    assert queue.get_by_id(latest.id).status == "inflight"
    assert {item.id for item in queue.list_due()} == {newer.id, other.id}


def test_product_interactions_never_coalesce_and_same_session_remains_ordered(tmp_path):
    backend, queue = client(tmp_path, lambda req: httpx.Response(503))
    first = enqueue(queue, "device_event:product_interaction")
    second = enqueue(queue, "device_event:product_interaction")
    door = enqueue(queue, "device_event:door_closed")
    assert queue.count_by_status("pending") == 3
    backend.sync_pending_queue()
    assert queue.get_by_id(first.id).attempt_count == 1
    assert queue.get_by_id(second.id).attempt_count == queue.get_by_id(door.id).attempt_count == 0
    assert queue.list_due() == []


@pytest.mark.parametrize("slow_kind", ["telemetry:weight", "telemetry:temp_cart"])
def test_slow_telemetry_http_cannot_block_commerce_worker(tmp_path, slow_kind):
    entered, release, commerce_sent = threading.Event(), threading.Event(), threading.Event()
    def handler(req):
        if json.loads(req.content)["marker"] == slow_kind:
            entered.set()
            assert release.wait(3)
        else:
            commerce_sent.set()
        return httpx.Response(200)
    backend, queue = client(tmp_path, handler)
    enqueue(queue, slow_kind)
    worker = BackendEventSync(backend, interval_seconds=.01)
    worker.start()
    try:
        assert entered.wait(2)
        enqueue(queue, "device_event:product_interaction")
        worker.wake()
        assert commerce_sent.wait(1)
        assert not release.is_set()
    finally:
        release.set()
        worker.stop()


def test_restart_recovers_claim_without_reenqueuing_or_losing_identity(tmp_path):
    queue = DurableQueue(tmp_path / "queue.db")
    first = enqueue(queue, "device_event:product_interaction")
    assert queue.claim(first.id)
    restarted = DurableQueue(tmp_path / "queue.db")
    restarted.recover_inflight()
    pending, = restarted.list_due()
    assert pending.event_id == first.event_id
    assert pending.idempotency_key == first.idempotency_key
    assert pending.payload == first.payload


def test_dead_finalize_ack_is_never_mistaken_for_success(tmp_path):
    backend, queue = client(tmp_path, lambda req: httpx.Response(409, json={"detail": "unpaid/stale session"}))
    assert backend.finalize_cart(session_id="current", payload={"items": []}, idempotency_key="finalize-current") is None
    backend.sync_pending_queue()
    assert backend.finalize_cart(session_id="current", payload={"items": []}, idempotency_key="finalize-current") is None
    assert queue.count_all() == 1
    assert queue.list_all()[0].status == "dead_letter"


def speculate(h, delta=-190):
    reading = WeightReading("shelf_2", 2000 + delta, time.monotonic())
    h.vision.observe_weight_change(reading, reference_weight_g=2000, minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)


def stable(h, delta=-190):
    event = WeightEvent("stable-speculation", "shelf_2", 2000, 2000 + delta, delta, time.monotonic() + .5, 5)
    assert h.processor.handle_weight(event) == []
    h.vision.submit_weight_event(event)
    return event


def test_speculation_reuses_one_frame_only_after_stable_weight_and_fusion(tmp_path, caplog):
    caplog.set_level("INFO")
    h = Harness(tmp_path)
    speculate(h)
    assert len(h.worker.jobs) == 1
    h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 2}))
    assert h.vision.poll_interactions() == []
    assert h.processor.cart.is_empty() and h.ledger.list_session("session-1") == []
    stable(h)
    assert len(h.worker.jobs) == 1
    result, = h.commit(h.vision.poll_interactions())
    assert result.status == FusionStatus.CONFIRMED
    assert result.quantity == 1 and h.processor.cart.quantity_of(MILO) == 1
    assert "SPECULATIVE_INFERENCE_REUSED" in caplog.text


@pytest.mark.parametrize("reason", ["age", "direction", "weight", "inventory", "invalid_frame", "stale_frame"])
def test_incompatible_speculation_discards_and_uses_normal_fresh_frame(tmp_path, reason):
    h = Harness(tmp_path)
    speculate(h)
    speculation = h.vision._speculative_jobs["shelf_2"]
    delta = -190
    if reason == "age":
        speculation.started_at -= 10
    elif reason == "direction":
        delta = 190
    elif reason == "weight":
        delta = -366
    elif reason == "inventory":
        h.vision.state.current["shelf_2"] = inventory("shelf_2", {MILO: 2, PEPSI: 2})
    frame = inventory("shelf_2", {MILO: 3, PEPSI: 2}, valid=reason != "invalid_frame")
    if reason == "stale_frame":
        frame = replace(frame, frame_captured_at_monotonic=speculation.started_at - 1)
    h.worker.jobs[-1][3].set_result(frame)
    stable(h, delta)
    if reason in {"invalid_frame", "stale_frame"}:
        assert h.vision.poll_interactions() == []
    assert len(h.worker.jobs) == 2
    assert h.processor.cart.is_empty()
    assert h.worker.jobs[-1][1:3] == ("interaction", 1)


def test_speculative_incomplete_counts_do_not_bypass_stable_frame_validation(tmp_path):
    h = Harness(tmp_path)
    speculate(h)
    # The raw transition grows while the first image is being inferred.
    speculate(h, -366)
    h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 2}))
    stable(h, -366)
    assert h.vision.poll_interactions() == []
    assert len(h.worker.jobs) == 2
    h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 2}, sequences=(2,)))
    result, = h.commit(h.vision.poll_interactions())
    assert result.quantity == 2 and result.status == FusionStatus.CONFIRMED
    assert len(h.worker.jobs) == 2  # No visual retry for a unique CPU completion.


def test_speculation_never_runs_continuously_or_for_inactive_or_idle_shelves(tmp_path):
    h = Harness(tmp_path)
    for _ in range(10):
        speculate(h)
    assert len(h.worker.jobs) == 1
    h.vision.observe_weight_change(WeightReading("shelf_1", 1800, time.monotonic()), reference_weight_g=2000,
                                  minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)
    assert len(h.worker.jobs) == 1
    h.vision.end_session()
    speculate(h)
    assert len(h.worker.jobs) == 1


def test_raw_only_speculation_is_discarded_on_restart_without_commerce(tmp_path):
    h = Harness(tmp_path)
    speculate(h)
    h.vision.start_session("session-1")
    assert not h.vision._speculative_jobs
    assert h.ledger.list_session("session-1") == []
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize("burst_frames", [1, 3])
def test_controller_starts_inference_before_weight_settles_then_reuses_it(tmp_path, burst_frames):
    h = Harness(tmp_path)
    h.vision._burst_frames = burst_frames
    controller = SessionController.__new__(SessionController)
    controller._settings = replace(load_settings(str(tmp_path / "absent.env")), active_shelves=("shelf_2",))
    controller._hardware = HardwareStatus(cabinet_code="CAB-1", device_code="PI-1")
    controller._edge_event_processor = h.processor
    controller._shelf_vision = h.vision
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext("session-1", "S1", "cabinet-1", "CAB-1", None, "shopping"))
    detector = WeightEventDetector(WeightEventDetectorConfig(stable_window_size=2, settling_time_ms=500, cooldown_ms=0))
    detector.reset({"shelf_2": 2000})
    controller._weight_event_detector = detector
    started = time.monotonic()
    controller._handle_weight(1810, shelf_id="shelf_2", timestamp_monotonic=started)
    assert len(h.worker.jobs) == 1
    assert h.worker.jobs[0][2] == burst_frames
    onset = detector._states["shelf_2"].onset
    assert onset is not None
    assert h.processor._fusion._weights == []  # No stable event yet.
    h.worker.jobs[-1][3].set_result(inventory("shelf_2", {MILO: 3, PEPSI: 2}))
    controller._handle_weight(1810, shelf_id="shelf_2", timestamp_monotonic=started + .01)
    assert h.processor.cart.is_empty()
    controller._handle_weight(1810, shelf_id="shelf_2", timestamp_monotonic=started + .52)
    assert len(h.worker.jobs) == 1
    result, = h.commit(h.vision.poll_interactions())
    assert result.onset_id == onset.onset_id
    assert result.status == FusionStatus.CONFIRMED
    assert h.processor.cart.quantity_of(MILO) == 1


def test_cancelling_queued_speculation_does_not_kill_persistent_model_worker(tmp_path):
    h = Harness(tmp_path)
    entered, release = threading.Event(), threading.Event()
    def infer(image):
        entered.set()
        assert release.wait(2)
        return [ModelDetection("milo", .95)]
    cameras = SimpleNamespace(shelf_ids=("shelf_2",), latest_sequence=lambda shelf: 0,
                              latest_after=lambda *args, **kwargs: CapturedFrame(1, time.monotonic(), object()))
    factory = Mock(return_value=SimpleNamespace(infer=infer, close=Mock()))
    worker = InferenceWorker(cameras=cameras, catalog=h.catalog, shelves=h.shelves, engine_factory=factory)
    cancelled = worker.submit("shelf_2", purpose="interaction", frame_count=1)
    assert cancelled.cancel()
    worker.start()
    try:
        active = worker.submit("shelf_2", purpose="interaction", frame_count=1)
        assert entered.wait(1)
        assert not active.cancel()  # Running inference remains safely owned by the worker.
        release.set()
        assert active.result(timeout=2).counts[MILO] == 1
        assert worker.submit("shelf_2", purpose="interaction", frame_count=1).result(timeout=2).valid
        factory.assert_called_once()
    finally:
        release.set()
        worker.stop()
