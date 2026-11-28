from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from backend_client import BackendClient
from checkout import CheckoutCoordinator, FinalWeightWindow
from config import load_settings
from durable_queue import DurableQueue
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from final_reconciliation import FinalInventoryReconciler
from models import EventAction, FusionResult, FusionStatus, PlacementStatus, ShelfInventory, WeightReading
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from shelf_config import load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator, ShelfVisionState
from temp_cart import TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


class Worker:
    def __init__(self):
        self.calls = []; self.jobs = {}; self.complete = True; self.counts = {}
    def submit(self, shelf, *, purpose, frame_count, **kwargs):
        self.calls.append((shelf, purpose, frame_count))
        future = Future(); self.jobs[shelf] = future
        if self.complete:
            future.set_result(ShelfInventory(shelf, self.counts[shelf], {sku: .99 for sku in self.counts[shelf]},
                captured_at_monotonic=11, frame_captured_at_monotonic=11, frame_sequences=(10, 11)))
        return future


@pytest.fixture
def pipeline(tmp_path):
    shared = tmp_path / "store.db"
    settings = replace(load_settings(), cabinet_id="cabinet", event_ledger_db_path=str(shared), queue_db_path=str(shared),
        background_sync_enabled=True, active_shelves=("shelf_1", "shelf_2"))
    shelves = load_default_shelf_configuration(); catalog = load_default_catalog(shelves)
    queue = DurableQueue(shared); ledger = EventLedger(shared)
    backend = BackendClient(settings, queue=queue, client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ack_state": "COMPLETED"})), base_url="http://backend/api/v1"))
    fusion = SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig())
    processor = EdgeEventProcessor(fusion=fusion, ledger=ledger, reducer=TempCartReducer(catalog),
        atomic_outbox_writer=backend.persist_product_outbox, wake_outbox=backend.wake_outbox)
    session_id = str(uuid4()); processor.start_session(session_id)
    worker = Worker(); worker.counts = {"shelf_1": {"milo_180ml": 4}, "shelf_2": {"th_true_milk_110ml": 4}}
    vision = ShelfVisionCoordinator(worker=worker, ledger=ledger, shelves=shelves, fusion=fusion,
        burst_frames=1, baseline_frames=3, final_frames=3)
    baseline = {shelf: ShelfInventory(shelf, counts.copy(), {sku: .99 for sku in counts}, 1)
                for shelf, counts in worker.counts.items()}
    vision._state = ShelfVisionState(session_id, baseline=baseline, current=dict(baseline), status="active")
    vision._persist()
    detector = WeightEventDetector(WeightEventDetectorConfig(minimum_delta_g=45, stable_window_size=3, settling_time_ms=0))
    weights = {"shelf_1": 760., "shelf_2": 452.}; detector.reset(weights)
    reconciler = FinalInventoryReconciler(catalog, shelves)
    checkout = CheckoutCoordinator(settings=settings, processor=processor, detector=detector, vision=vision,
        reconciler=reconciler, backend=backend, catalog=catalog)
    checkout.begin(session_id, weights)
    return SimpleNamespace(**locals())


def result(action=EventAction.PICKUP, *, identity=None, delta=-190, status=FusionStatus.CONFIRMED,
           sku="milo_180ml", group=None, quantity=1, weight_id=None):
    identity = identity or str(uuid4())
    return FusionResult(identity, action, status, sku if status == FusionStatus.CONFIRMED else None, None,
        "shelf_1" if action == EventAction.PICKUP else None, "shelf_1" if action == EventAction.RETURN else None,
        "shelf_1", PlacementStatus.CORRECT, .99, delta, 190, 1, 9,
        evidence={"weight_event_id": weight_id or identity, "reason": "aggregate_weight_mismatch",
            "weight": {"shelf_id": "shelf_1", "before_weight_g": 760, "after_weight_g": 570,
                       "delta_weight_g": delta, "sample_count": 5}}, interaction_group_id=group, quantity=quantity)


def close_with_samples(p, weights=None, *, lock=True):
    weights = weights or p.checkout.expected_weights()
    p.checkout.close(p.session_id, now=10, unix_ms=1780000000000)
    if lock: p.checkout.confirm_lock(door_closed=True)
    for index in range(5):
        for shelf, value in weights.items():
            p.checkout.observe_final_weight(shelf, 10 + (index + 1) * .11, value)


def test_signed_pickup_return_and_bundle_weight_counted_once(pipeline):
    p = pipeline
    p.processor.commit_reconciliation([result()])
    assert p.checkout.expected_weights()["shelf_1"] == 570
    p.processor.commit_reconciliation([result(EventAction.RETURN, delta=190)])
    assert p.checkout.expected_weights()["shelf_1"] == 760
    group = "bundle"; weight_id = "one-physical-transition"
    p.processor.commit_reconciliation([result(group=group, weight_id=weight_id, delta=-380),
        result(sku="pepsi_can_330ml", group=group, weight_id=weight_id, delta=-380)])
    assert p.checkout.expected_weights()["shelf_1"] == 380


def test_active_drift_is_only_metadata_and_matching_clears_it(pipeline):
    p = pipeline; before = p.processor.cart.snapshot()
    p.checkout.observe_drift("shelf_1", 740)
    assert p.checkout.suspicious == {"shelf_1"}
    assert p.processor.cart.snapshot() == before and not p.ledger.list_session(p.session_id)
    p.checkout.observe_drift("shelf_1", 760)
    assert not p.checkout.suspicious


def test_fast_final_skips_all_final_ai_and_commits_immutable_outbox(pipeline):
    p = pipeline; close_with_samples(p)
    final = p.checkout.advance(10.56)
    assert final["final_status"] == "FAST_FINAL" and final["final_items"] == []
    assert not p.worker.calls
    assert p.ledger.load_session_final(p.session_id) == final
    assert p.queue.list_all()[-1].payload == final
    assert p.checkout.advance(20) == final
    assert len([item for item in p.queue.list_all() if item.item_type == "session:session_final"]) == 1


@pytest.mark.parametrize("waiting", ["lock", "drain", "weight"])
def test_parallel_join_waits_for_each_branch_independently(pipeline, waiting):
    p = pipeline; close_with_samples(p, lock=waiting != "lock")
    if waiting == "drain": p.detector.observe_onset(WeightReading("shelf_1", 570, 9.9))
    if waiting == "weight": p.checkout.windows["shelf_2"].samples.clear()
    assert p.checkout.advance(10.56) is None
    assert p.checkout.drain_result == (None if waiting == "drain" else "DRAINED")
    assert p.checkout.weight_result == (None if waiting == "weight" else "STABLE")
    assert p.checkout.lock_confirmed == (waiting != "lock")
    assert {"lock_started_at_monotonic_ms", "drain_started_at_monotonic_ms", "final_weight_started_at_monotonic_ms"} <= p.checkout.trace.keys()
    assert not p.worker.calls


@pytest.mark.parametrize("abnormal", ["DOOR_TAMPER", "SENSOR_UNAVAILABLE", "LOCK_UNKNOWN", "POST_CLOSE_INTERACTION", "STUCK_OPEN"])
def test_abnormal_hardware_never_fast_final_or_charge(pipeline, abnormal):
    p = pipeline; close_with_samples(p); p.checkout.mark_abnormal(abnormal)
    final = p.checkout.advance(10.56)
    assert final["final_status"] == "REVIEW_REQUIRED" and abnormal in final["reasons"]
    assert not p.worker.calls


def test_preclose_onset_drains_and_postclose_onset_cannot_emit_cart_event(pipeline):
    p = pipeline
    p.detector.observe_onset(WeightReading("shelf_1", 570, 9.9))
    onset = p.detector.active_onset("shelf_1"); assert onset.started_at_monotonic < 10
    p.checkout.close(p.session_id, now=10)
    events = [p.detector.process(WeightReading("shelf_1", 570, 10 + i * .1), allow_new_onset=False) for i in range(5)]
    assert len([event for event in events if event]) == 1
    assert next(event for event in events if event).onset_id == onset.onset_id
    events = [p.detector.process(WeightReading("shelf_1", 380, 11 + i * .1), allow_new_onset=False) for i in range(5)]
    assert not any(events) and p.detector.active_onset("shelf_1") is None
    for i in range(5): p.checkout.observe_final_weight("shelf_1", 11 + i * .11, 380)
    assert "POST_CLOSE_INTERACTION" in p.checkout.abnormal


def test_drain_timeout_explicit_even_when_other_branches_ready(pipeline):
    p = pipeline; close_with_samples(p)
    p.detector.observe_onset(WeightReading("shelf_1", 570, 9.9))
    p.checkout.advance(10.56)
    for shelf, value in p.weights.items():
        for i in range(5): p.checkout.observe_final_weight(shelf, 20 + i * .11, value)
    final = p.checkout.advance(20.45)
    assert final["final_status"] == "REVIEW_REQUIRED" and "DRAIN_TIMEOUT" in final["reasons"]
    assert not p.worker.calls


@pytest.mark.parametrize("failure", ["weight", "lock"])
def test_sensor_lock_timeouts_require_review(pipeline, failure):
    p = pipeline; close_with_samples(p, lock=failure != "lock")
    final = p.checkout.advance(21)
    assert final["final_status"] == "REVIEW_REQUIRED"
    assert ("WEIGHT_TIMEOUT" if failure == "weight" else "LOCK_UNKNOWN") in final["reasons"]


def test_unique_recovery_requests_only_affected_shelf(pipeline):
    p = pipeline
    p.processor.commit_reconciliation([result(status=FusionStatus.UNRESOLVED)])
    p.worker.counts["shelf_1"] = {"milo_180ml": 3}
    p.detector.reset({"shelf_1": 570, "shelf_2": 452})  # The unresolved transition settled before close.
    close_with_samples(p, {"shelf_1": 570, "shelf_2": 452})
    final = p.checkout.advance(10.56)
    assert p.worker.calls == [("shelf_1", "final", 3)]
    assert final["final_status"] == "RECOVERED_FINAL" and final["final_items"] == [{"sku": "milo_180ml", "quantity": 1}]
    assert p.processor.cart.uncertain_events == 0


@pytest.mark.parametrize("reason", ["suspicious", "mismatch", "ambiguous", "ai_timeout"])
def test_failed_fast_final_uses_targeted_recovery_or_review(pipeline, reason):
    p = pipeline
    if reason == "suspicious": p.checkout.suspicious.add("shelf_1")
    else:
        p.processor.commit_reconciliation([result(status=FusionStatus.UNRESOLVED)])
        p.detector.reset({"shelf_1": 570, "shelf_2": 452})
    if reason == "ai_timeout": p.worker.complete = False
    close_with_samples(p, {"shelf_1": 760 if reason == "suspicious" else 570, "shelf_2": 452})
    final = p.checkout.advance(10.56)
    assert p.worker.calls == [("shelf_1", "final", 3)]
    if reason == "ai_timeout":
        assert final is None
        for shelf, value in p.checkout.final_weights.items():
            for i in range(5): p.checkout.observe_final_weight(shelf, 20.6 + i * .11, value)
        final = p.checkout.advance(21.05)
        assert final["final_status"] == "REVIEW_REQUIRED" and "AI_TIMEOUT" in final["reasons"]
    elif reason == "suspicious": assert final["final_status"] == "RECOVERED_FINAL"
    else: assert final["final_status"] == "REVIEW_REQUIRED"  # Weight alone cannot recover missing vision count change.


def test_final_and_outbox_rollback_together_and_recover_after_restart(pipeline):
    p = pipeline; close_with_samples(p)
    original = p.backend.persist_session_final_outbox
    def fail(connection, session_id, payload):
        original(connection, session_id, payload)
        raise RuntimeError("power loss before final COMMIT")
    p.backend.persist_session_final_outbox = fail
    with pytest.raises(RuntimeError): p.checkout.advance(10.56)
    assert p.ledger.load_session_final(p.session_id) is None
    assert not [item for item in p.queue.list_all() if item.item_type == "session:session_final"]
    p.backend.persist_session_final_outbox = original
    final = p.checkout.advance(10.56)
    restored = CheckoutCoordinator(settings=p.settings, processor=p.processor, detector=p.detector, vision=p.vision,
        reconciler=p.reconciler, backend=p.backend, catalog=p.catalog)
    assert restored.restore(p.session_id)
    assert restored.advance(99)["final_event_id"] == final["final_event_id"]
    assert len([item for item in p.queue.list_all() if item.item_type == "session:session_final"]) == 1
    with pytest.raises(RuntimeError): p.processor.commit_reconciliation([result()])


def test_final_does_not_overtake_product_or_checkout_started_ack(pipeline):
    p = pipeline
    p.processor.commit_reconciliation([result()]); p.detector.reset(p.checkout.expected_weights())
    close_with_samples(p); p.checkout.advance(10.56)
    final = p.queue.list_all()[-1]
    assert not p.backend._send_queue_item(final)
    product = next(item for item in p.queue.list_all() if item.item_type == "device_event:product_interaction")
    assert product.payload["payload_json"]["interaction_sequence"] == 1
    assert p.backend._send_queue_item(product)
    assert not p.backend._send_queue_item(final)
    checkout = next(item for item in p.queue.list_all() if item.item_type == "device_event:checkout_started")
    assert p.backend._send_queue_item(checkout)
    assert p.backend._send_queue_item(final)
    assert p.backend.session_final_ack(p.session_id)["ack_state"] == "COMPLETED"


@pytest.mark.parametrize("ack_state", ["AWAITING_EVENTS", "RETRYABLE_FAILURE"])
def test_recoverable_ack_is_retried_with_same_final_id(pipeline, ack_state):
    p = pipeline; close_with_samples(p); p.checkout.advance(10.56)
    checkout, final = p.queue.list_all(); p.backend._send_queue_item(checkout)
    p.backend._client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(202,
        json={"ack_state": ack_state})), base_url="http://backend/api/v1")
    assert not p.backend._send_queue_item(final)
    retried = p.queue.get_by_id(final.id)
    assert retried.status == "pending" and retried.event_id == f"{p.session_id}:final"
    assert p.backend.session_final_ack(p.session_id) is None


def test_legacy_pre_order_failure_requeues_the_same_immutable_final(pipeline):
    p = pipeline; close_with_samples(p); p.checkout.advance(10.56)
    checkout, final = p.queue.list_all()
    assert p.backend._send_queue_item(checkout)
    old = {"ack_state": "PAYMENT_FAILED", "session_id": p.session_id,
        "final_event_id": f"{p.session_id}:final", "order_id": None}
    p.queue.mark_sent(final.id, status_code=200, response_json=old)
    p.backend._client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200,
        json={**old, "ack_state": "RETRYABLE_FAILURE" if request.method == "GET" else "COMPLETED"})),
        base_url="http://backend/api/v1")
    p.backend._refresh_settlement(p.session_id, final.id)
    retry = p.queue.get_by_id(final.id)
    assert retry.status == "pending" and retry.payload == final.payload
    assert retry.event_id == final.event_id and retry.idempotency_key == final.idempotency_key
    assert p.backend._send_queue_item(retry)
    assert p.backend.session_final_ack(p.session_id)["ack_state"] == "COMPLETED"


@pytest.mark.parametrize("values", [[100, 100, 100, 100, 120], [100, 100.5, 101, 101.5, 102]])
def test_final_window_rejects_spread_and_slope(pipeline, values):
    window = FinalWeightWindow(pipeline.settings)
    for i, value in enumerate(values): window.add(10 + .11 * i, value)
    assert window.stable(10.45) is None
    assert window.stable(12) is None


def test_only_fresh_real_uart_samples_count_for_final_weight(pipeline):
    p = pipeline
    controller = SessionController(settings=p.settings, bridge=SimpleNamespace(send_command=lambda *a, **k: True),
        backend=p.backend, catalog=p.catalog, edge_event_processor=p.processor, weight_event_detector=p.detector,
        shelf_vision=p.vision, final_reconciler=p.reconciler)
    controller._checkout.begin(p.session_id, p.weights)
    controller._checkout.close(p.session_id, now=10)
    for i in range(10): controller._handle_weight(760, shelf_id="shelf_1", timestamp_monotonic=10 + .1 * i, fresh=False)
    assert not controller._checkout.windows["shelf_1"].samples
    controller._handle_weight(760, shelf_id="shelf_1", timestamp_monotonic=11.0)
    assert not controller._checkout.windows["shelf_1"].samples
    controller._handle_weight(760, shelf_id="shelf_1", timestamp_monotonic=11.1, final_sample=True, sample_sequence=1)
    assert len(controller._checkout.windows["shelf_1"].samples) == 1


def test_duplicate_adc_sequences_do_not_fake_final_weight_stability(pipeline):
    p = pipeline; p.checkout.close(p.session_id, now=10)
    for i in range(10):
        p.checkout.observe_final_weight("shelf_1", 10.1 + i * .11, 760, sample_sequence=42)
    assert len(p.checkout.windows["shelf_1"].samples) == 1
    assert p.checkout.windows["shelf_1"].stable(11.1) is None
    for i in range(4):
        p.checkout.observe_final_weight("shelf_1", 11.2 + i * .11, 760, sample_sequence=43+i)
    assert p.checkout.windows["shelf_1"].stable(11.54) == 760


def test_adc_sequence_rollover_and_out_of_order_rejection(pipeline):
    p = pipeline; p.checkout.close(p.session_id, now=10)
    for i, sequence in enumerate([0xFFFFFFFE, 0xFFFFFFFF, 0, 1, 2]):
        p.checkout.observe_final_weight("shelf_1", 10.1 + i * .11, 760, sample_sequence=sequence)
    assert p.checkout.windows["shelf_1"].stable(10.55) == 760
    p.checkout.observe_final_weight("shelf_1", 10.56, 900, sample_sequence=1)
    assert p.checkout.windows["shelf_1"].stable(10.57) == 760


def test_parser_requires_complete_mcu_post_close_proof():
    from uart_parser import parse_uart_line
    valid = parse_uart_line("SHELF_1: TOTAL=760.0; FINAL=1; SAMPLE_SEQ=42; AFTER_CLOSE=1")
    assert valid.payload == {"shelf_id": 1, "final_sample": True, "sample_sequence": 42}
    for metadata in ["", "; FINAL=1", "; FINAL=1; SAMPLE_SEQ=42; AFTER_CLOSE=0",
                     "; FINAL=1; SAMPLE_SEQ=4294967296; AFTER_CLOSE=1"]:
        assert not parse_uart_line("SHELF_1: TOTAL=760.0" + metadata).payload.get("final_sample")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 0, -1])
def test_unsafe_checkout_configuration_rejected(pipeline, value):
    with pytest.raises(ValueError): replace(pipeline.settings, final_weight_max_slope_g_per_sec=value)


def make_controller(p):
    from models import SessionContext
    commands = []
    controller = SessionController(settings=p.settings,
        bridge=SimpleNamespace(send_command=lambda command, **kwargs: commands.append(command) or True),
        backend=p.backend, catalog=p.catalog, edge_event_processor=p.processor, weight_event_detector=p.detector,
        shelf_vision=p.vision, final_reconciler=p.reconciler)
    controller._sessions.start(SessionContext(p.session_id, "CASE", "cabinet", "CAB", None, "shopping"))
    controller._checkout.begin(p.session_id, p.weights)
    return controller, commands


def test_stuck_open_is_durable_warning_without_fake_close_or_charge(pipeline, monkeypatch):
    p = pipeline; controller, commands = make_controller(p)
    controller._handle_door("open")
    opened = controller._door_opened_monotonic
    monkeypatch.setattr("session_controller.time.monotonic", lambda: opened + 181)
    controller._check_open_door_duration(); controller._maybe_finalize_session()
    assert controller.session.door_closed_at is None and controller._checkout.boundary is None
    assert controller._checkout.abnormal == {"STUCK_OPEN"}
    types = [item.item_type for item in p.queue.list_all()]
    assert "device_event:door_open_warning" in types and "device_event:stuck_open" in types
    assert "session:session_final" not in types and "UNLOCK" not in commands
    assert p.ledger.load_checkout_state(p.session_id)["door_opened_at_unix_ms"] > 0


def test_relay_timeout_and_lock_alone_do_not_finalize(pipeline):
    from models import UartMessage
    controller, _ = make_controller(pipeline)
    controller._handle_door("open")
    controller._handle_uart_message(UartMessage(kind="relay", raw="RELAY: off", text="off"))
    controller._handle_lock("locked")
    assert controller.session.door_closed_at is None and controller._checkout.boundary is None
    assert not controller._checkout.lock_confirmed
    assert not [item for item in pipeline.queue.list_all() if item.item_type == "session:session_final"]


def test_final_commit_blocks_new_unlock_until_completed_ack(pipeline):
    p = pipeline; controller, commands = make_controller(p)
    controller._handle_door("open"); controller._handle_door("closed")
    assert controller._checkout.boundary is not None
    assert "FINAL_WEIGHT_SNAPSHOT" in commands
    assert controller.request_unlock() is False
    assert "UNLOCK" not in commands


def test_restart_preserves_unix_close_but_discards_old_monotonic_trace(pipeline):
    p = pipeline; p.checkout.close(p.session_id, now=10, unix_ms=1780000000000)
    restored = CheckoutCoordinator(settings=p.settings, processor=p.processor, detector=p.detector, vision=p.vision,
        reconciler=p.reconciler, backend=p.backend, catalog=p.catalog)
    assert restored.restore(p.session_id)
    assert restored.door_closed_unix_ms == 1780000000000
    assert "door_closed_detected_at_monotonic_ms" not in restored.trace
    assert restored.suspicious == set(p.settings.active_shelves)


def test_fast_final_supports_single_active_shelf_without_waiting_for_shelf_two(pipeline):
    p = pipeline
    settings = replace(p.settings, active_shelves=("shelf_1",))
    p.vision._active_shelves = settings.active_shelves
    p.vision.state.baseline.pop("shelf_2"); p.vision.state.current.pop("shelf_2")
    p.checkout = CheckoutCoordinator(settings=settings, processor=p.processor, detector=p.detector, vision=p.vision,
        reconciler=p.reconciler, backend=p.backend, catalog=p.catalog)
    p.checkout.begin(p.session_id, {"shelf_1": 760})
    close_with_samples(p, {"shelf_1": 760})
    final = p.checkout.advance(10.56)
    assert final["final_status"] == "FAST_FINAL" and set(final["actual_final_weight_per_shelf"]) == {"shelf_1"}
    assert not p.worker.calls


def test_confirmed_preclose_drain_explains_transient_drift_without_final_ai(pipeline):
    p = pipeline
    p.checkout.observe_drift("shelf_1", 570)  # Stable pickup, vision still pending.
    assert p.checkout.suspicious == {"shelf_1"}
    p.detector.reset({"shelf_1": 570, "shelf_2": 452})
    close_with_samples(p, {"shelf_1": 570, "shelf_2": 452})
    p.processor.commit_reconciliation([result()])  # Pre-close job finishes draining.
    final = p.checkout.advance(10.56)
    assert final["final_status"] == "FAST_FINAL" and not p.worker.calls
    assert final["final_items"] == [{"sku": "milo_180ml", "quantity": 1}]
    assert not p.checkout.suspicious


def test_restart_suspicion_cannot_be_cleared_by_matching_weight_alone(pipeline):
    p = pipeline
    restored = CheckoutCoordinator(settings=p.settings, processor=p.processor, detector=p.detector, vision=p.vision,
        reconciler=p.reconciler, backend=p.backend, catalog=p.catalog)
    assert not restored.restore(p.session_id)
    for shelf, weight in p.weights.items(): restored.observe_drift(shelf, weight)
    assert restored.suspicious == set(p.settings.active_shelves)


def test_completed_ack_requires_current_safe_hardware_before_session_ready(pipeline):
    p = pipeline; controller, _ = make_controller(p)
    close_with_samples(p); p.checkout.advance(10.56)
    controller._checkout = p.checkout
    p.backend.session_final_ack = lambda session_id: {"ack_state": "COMPLETED"}
    controller._hardware.door_state = "unknown"; controller._hardware.lock_state = "unknown"
    controller._maybe_finalize_session()
    assert controller.session is not None and controller.hardware_status.sync_state == "review_required"
    controller._hardware.door_state = "closed"; controller._hardware.lock_state = "locked"
    controller._maybe_finalize_session()
    assert controller.session is None


def test_reopening_after_final_commit_keeps_admission_gate_closed(pipeline):
    p = pipeline; controller, commands = make_controller(p)
    close_with_samples(p); p.checkout.advance(10.56); controller._checkout = p.checkout
    p.backend.session_final_ack = lambda session_id: {"ack_state": "COMPLETED"}
    controller._handle_door("open")
    controller._hardware.lock_state = "locked"
    controller._maybe_finalize_session()
    assert controller.session is not None and "DOOR_REOPENED_AFTER_CLOSE" in p.checkout.abnormal
    assert controller.request_unlock() is False and "UNLOCK" not in commands


@pytest.mark.parametrize("line,state,previous", [
    ("DOOR: opened", "open", "closed"),
    ("DOOR: closed", "closed", "open"),
])
def test_parsed_physical_door_event_logged_with_session_and_hardware(pipeline, caplog, line, state, previous):
    from uart_parser import parse_uart_line
    controller, _ = make_controller(pipeline)
    if state == "closed":
        controller._handle_uart_message(parse_uart_line("DOOR: opened"))
    controller._hardware.door_state = previous
    controller._hardware.lock_state = "unlocked"
    controller._hardware.relay_state = "on"
    with caplog.at_level("INFO", logger="session_controller"):
        controller._handle_uart_message(parse_uart_line(line))
    assert f"DOOR_EVENT_RECEIVED session={pipeline.session_id} state={state} previous_state={previous}" in caplog.text
    assert "lock_state=unlocked relay_state=on" in caplog.text
    assert controller._hardware.door_state == state


def test_valid_parsed_open_close_starts_parallel_checkout_once(pipeline, caplog):
    from uart_parser import parse_uart_line
    controller, commands = make_controller(pipeline)
    with caplog.at_level("INFO"):
        for line in ("LOCK: unlocked", "DOOR: opened", "SESSION: started", "DOOR: closed"):
            controller._handle_uart_message(parse_uart_line(line))
        boundary = controller._checkout.boundary
        closed_at = controller.session.door_closed_at
        controller._handle_uart_message(parse_uart_line("LOCK: locked"))
        controller._handle_uart_message(parse_uart_line("SESSION: ended"))
        controller._handle_uart_message(parse_uart_line("DOOR: closed"))
    assert controller.session.door_opened_at is not None and closed_at is not None
    assert boundary is not None and controller._checkout.boundary == boundary
    assert controller.session.door_closed_at == closed_at and controller._checkout.lock_confirmed
    for stage in ("door_closed_detected", "lock_started", "drain_started", "final_weight_started"):
        records = [record.message for record in caplog.records if f"stage={stage} " in record.message]
        assert len(records) == 1
        assert f"session={pipeline.session_id}" in records[0]
    assert commands.count("FINAL_WEIGHT_SNAPSHOT") == 1
    assert commands.count("STATUS") == 1
    # Beginning checkout never emits a payable final before all branches finish.
    assert not [item for item in pipeline.queue.list_all() if item.item_type == "session:session_final"]


def test_close_before_open_logged_and_rejected_even_with_closed_status(pipeline, caplog):
    from uart_parser import parse_uart_line
    controller, commands = make_controller(pipeline)
    controller._handle_uart_message(parse_uart_line("STATUS: door=closed;lock=locked;relay=off"))
    with caplog.at_level("INFO", logger="session_controller"):
        controller._handle_uart_message(parse_uart_line("DOOR: closed"))
    assert f"DOOR_CLOSE_IGNORED_BEFORE_OPEN session={pipeline.session_id}" in caplog.text
    assert "state=closed previous_state=closed lock_state=locked relay_state=off" in caplog.text
    assert "door_opened_at=None door_closed_at=None" in caplog.text
    assert controller.session.door_opened_at is None and controller.session.door_closed_at is None
    assert controller._checkout.boundary is None and "FINAL_WEIGHT_SNAPSHOT" not in commands
    assert not [item for item in pipeline.queue.list_all() if item.item_type in {
        "session:session_final", "device_event:checkout_started",
    }]


@pytest.mark.parametrize("line", [
    "LOCK: locked", "SESSION: ended", "RELAY: off", "STATUS: door=closed;lock=locked;relay=off",
])
def test_non_physical_uart_messages_cannot_close_checkout(pipeline, caplog, line):
    from uart_parser import parse_uart_line
    controller, commands = make_controller(pipeline)
    # Even an unsafe legacy flag cannot turn relay state into MC-38 evidence.
    controller._settings = replace(controller._settings, lock_close_is_door_close=True)
    controller._handle_uart_message(parse_uart_line("DOOR: opened"))
    with caplog.at_level("INFO"):
        controller._handle_uart_message(parse_uart_line(line))
    assert controller.session.door_closed_at is None and controller._checkout.boundary is None
    assert not controller._checkout.lock_confirmed and "FINAL_WEIGHT_SNAPSHOT" not in commands
    assert "stage=door_closed_detected" not in caplog.text and "DOOR_EVENT_RECEIVED" not in caplog.text
    assert not [item for item in pipeline.queue.list_all() if item.item_type == "session:session_final"]


def test_open_before_unlock_error_stays_nonpayable(pipeline):
    from uart_parser import parse_uart_line
    controller, commands = make_controller(pipeline)
    controller._handle_uart_message(parse_uart_line("ERROR: DOOR_OPEN_BEFORE_UNLOCK"))
    controller._handle_uart_message(parse_uart_line("DOOR: closed"))
    assert controller._hardware.sync_state == "failed"
    assert controller._hardware.sync_message == "DOOR_OPEN_BEFORE_UNLOCK"
    assert controller._checkout.abnormal == {"DOOR_OPEN_BEFORE_UNLOCK"}
    assert controller.session.door_opened_at is None and controller.session.door_closed_at is None
    assert controller._checkout.boundary is None and "FINAL_WEIGHT_SNAPSHOT" not in commands
    assert not [item for item in pipeline.queue.list_all() if item.item_type == "session:session_final"]


def test_physical_reopen_reclose_cannot_replace_boundary_or_restore_fast_final(pipeline):
    from uart_parser import parse_uart_line
    controller, commands = make_controller(pipeline)
    for line in ("DOOR: opened", "DOOR: closed", "LOCK: locked"):
        controller._handle_uart_message(parse_uart_line(line))
    boundary = controller._checkout.boundary
    closed_at = controller.session.door_closed_at
    controller._handle_uart_message(parse_uart_line("DOOR: opened"))
    controller._handle_uart_message(parse_uart_line("DOOR: closed"))
    assert "DOOR_REOPENED_AFTER_CLOSE" in controller._checkout.abnormal
    assert controller._checkout.boundary == boundary and controller.session.door_closed_at == closed_at
    assert commands.count("FINAL_WEIGHT_SNAPSHOT") == 1
    assert controller.request_unlock() is False and "UNLOCK" not in commands


@pytest.mark.parametrize('prior', ['PAYMENT_REQUIRED', 'PAYMENT_FAILED'])
def test_verified_partial_settlement_recovery_replays_same_final_and_accepts_debt_ack(pipeline, prior):
    p = pipeline; close_with_samples(p); p.checkout.advance(10.56)
    checkout, final = p.queue.list_all()
    assert p.backend._send_queue_item(checkout)
    pending = {'ack_state': prior, 'session_id': p.session_id,
        'final_event_id': f'{p.session_id}:final', 'order_id': 'test-order'}
    p.queue.mark_sent(final.id, status_code=200, response_json=pending)
    completed = {**pending, 'ack_state': 'COMPLETED', 'settlement_state': 'SETTLED_WITH_DEBT',
        'total': 65000, 'charged': 50000, 'debt_original': 15000, 'debt_remaining': 15000,
        'wallet_balance_after': 0, 'payment_status': 'partially_paid'}
    p.backend._client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200,
        json={**pending, 'settlement_retryable': True} if request.method == 'GET' else completed)),
        base_url='http://backend/api/v1')
    p.backend._refresh_settlement(p.session_id, final.id)
    replay = p.queue.get_by_id(final.id)
    assert replay.status == 'pending' and replay.payload == final.payload
    assert replay.idempotency_key == final.idempotency_key
    assert p.backend._send_queue_item(replay)
    ack = p.backend.session_final_ack(p.session_id)
    assert ack['ack_state'] == 'COMPLETED' and ack['settlement_state'] == 'SETTLED_WITH_DEBT'


@pytest.mark.parametrize('physical_safe', [True, False])
def test_partial_debt_ack_does_not_override_physical_checkout_safety(pipeline, physical_safe):
    p = pipeline; controller, commands = make_controller(p)
    controller._checkout.final_payload = {'final_status': 'FAST_FINAL', 'final_event_id': f'{p.session_id}:final', 'reasons': []}
    controller._checkout.boundary = 10
    p.backend.session_final_ack = lambda _: {'ack_state':'COMPLETED', 'settlement_state':'SETTLED_WITH_DEBT'}
    controller._hardware.door_state = 'closed'; controller._hardware.lock_state = 'locked'
    controller._checkout.lock_confirmed = physical_safe
    controller._maybe_finalize_session(force=True)
    assert (controller._sessions.current is None) == physical_safe
    assert 'UNLOCK' not in commands
