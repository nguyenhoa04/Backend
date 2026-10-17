from concurrent.futures import Future
from types import SimpleNamespace
import time

import pytest

from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import FusionStatus, ShelfInventory, WeightEvent
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from edge.pi_gateway.tests.legacy_shelf_layout import previous_demo_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer


MILO, PEPSI = "milo_180ml", "pepsi_can_330ml"
POCKY, NABATI, TH = "pocky_strawberry_38g", "nabati_cheese_50g", "th_true_milk_110ml"


class Shop:
    def __init__(self, path, *, shelves=None):
        self.shelves = shelves or previous_demo_shelf_configuration()
        self.catalog = load_default_catalog(self.shelves)
        self.ledger = EventLedger(path)
        self.fusion = SensorFusionEngine(catalog=self.catalog, shelves=self.shelves, config=SensorFusionConfig())
        self.sent = []
        self.processor = EdgeEventProcessor(fusion=self.fusion, ledger=self.ledger,
            reducer=TempCartReducer(self.catalog), on_confirmed=lambda session, result: self.sent.append(result) or True)
        self.processor.start_session("shop")
        self.stock = {key: dict(s.initial_quantities) for key, s in self.shelves.shelves.items()}
        snapshots = {key: self.inventory(key, counts).to_dict() for key, counts in self.stock.items()}
        self.ledger.save_vision_state("shop", status="door_open", baseline=snapshots, current=snapshots)
        self.jobs = []
        self.vision = self.coordinator()
        assert self.vision.start_session("shop")
        self.weights = {key: s.expected_initial_weight_g for key, s in self.shelves.shelves.items()}
        self.sequence = 0

    def inventory(self, shelf, counts):
        return ShelfInventory(shelf_id=shelf, counts=counts,
            confidences={sku: .95 for sku, qty in counts.items() if qty},
            captured_at_monotonic=time.monotonic(), frame_sequences=(len(self.jobs) + 1,) if hasattr(self, "jobs") else (1,), valid=True)

    def coordinator(self):
        def submit(shelf, *, purpose, frame_count):
            future = Future()
            self.jobs.append((shelf, purpose, future))
            return future
        return ShelfVisionCoordinator(worker=SimpleNamespace(submit=submit), ledger=self.ledger,
            shelves=self.shelves, fusion=self.fusion, active_shelves=("shelf_1", "shelf_2"),
            burst_frames=1, baseline_frames=3, final_frames=3,
            cart_quantity_provider=lambda sku: self.processor.cart.quantity_of(sku))

    def submit(self, shelf, delta):
        self.sequence += 1
        weight = WeightEvent(f"weight-{self.sequence}", shelf, self.weights[shelf],
            self.weights[shelf] + delta, delta, time.monotonic(), 5)
        self.weights[shelf] += delta
        self.processor.handle_weight(weight)
        self.vision.submit_weight_event(weight)
        return weight

    def complete(self, counts):
        shelf, _, future = self.jobs[-1]
        future.set_result(self.inventory(shelf, counts))
        return self.vision.poll_interactions()

    def commit(self, candidates):
        results = []
        for candidate in candidates:
            results.extend(self.processor.handle_vision(candidate))
            corrections = self.vision.reconcile_interaction(candidate)
            if corrections:
                results.extend(self.processor.commit_reconciliation(corrections))
            self.vision.acknowledge_interaction(candidate)
        return results


def test_unresolved_zero_frame_cannot_poison_next_inventory_reference(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    original = dict(s.stock["shelf_2"])
    s.submit("shelf_2", -75)
    zeros = {sku: 0 for sku in original}
    assert s.complete(zeros) == []  # Ordinary visual retry, not a cart mutation.
    candidate, = s.complete(zeros)
    result, = s.processor.handle_vision(candidate)
    assert result.status == FusionStatus.UNRESOLVED
    s.vision.acknowledge_interaction(candidate)
    assert s.vision.state.current["shelf_2"].counts == original
    assert s.ledger.load_vision_state("shop").current["shelf_2"]["counts"] == original
    assert s.processor.cart.total_quantity == 0
    s.submit("shelf_2", -113)
    candidate, = s.complete({**original, TH: 1})
    result, = s.processor.handle_vision(candidate)
    assert result.status == FusionStatus.CONFIRMED and result.sku_id == TH
    s.vision.acknowledge_interaction(candidate)
    assert s.processor.cart.quantity_of(TH) == 1
    assert s.processor.cart.uncertain_events == 1  # Do not hide the unmatched 75g.


def test_reference_advances_only_after_durable_confirmed_commit(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    candidate, = s.complete({MILO: 1, PEPSI: 2})
    assert s.vision.state.current["shelf_1"].counts == s.stock["shelf_1"]
    s.vision.acknowledge_interaction(candidate)  # Not committed: must retain pending evidence.
    assert s.ledger.load_vision_state("shop").pending_interactions
    s.processor.handle_vision(candidate)
    s.vision.acknowledge_interaction(candidate)
    assert s.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 2}
    assert not s.ledger.load_vision_state("shop").pending_interactions


def test_weight_guided_completion_updates_accounted_counts_before_next_pickup(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -380)
    results = s.commit(s.complete({MILO: 1, PEPSI: 2}))  # Only one removal visible, weight proves two.
    assert results[0].status == FusionStatus.CONFIRMED and results[0].quantity == 2
    assert s.vision.state.current["shelf_1"].counts == {MILO: 0, PEPSI: 2}
    s.submit("shelf_1", -335)
    results = s.commit(s.complete({MILO: 0, PEPSI: 1}))
    assert results[0].status == FusionStatus.CONFIRMED and results[0].sku_id == PEPSI
    assert s.processor.cart.total_quantity == 3
    assert s.processor.cart.uncertain_events == 0


def test_return_underflow_cannot_advance_reference(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", 190)
    candidate, = s.complete({MILO: 3, PEPSI: 2})
    result, = s.processor.handle_vision(candidate)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "return_quantity_exceeds_cart_quantity"
    s.vision.acknowledge_interaction(candidate)
    assert s.vision.state.current["shelf_1"].counts == s.stock["shelf_1"]


def test_sequential_pickups_and_pepsi_return_update_cart_before_door_close(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    for delta, counts in [(-190, {MILO: 1, PEPSI: 2}), (-335, {MILO: 1, PEPSI: 1}), (335, {MILO: 1, PEPSI: 2})]:
        event = s.submit("shelf_1", delta)
        candidates = s.complete(counts)
        results = s.commit(candidates)
        assert results[0].status == FusionStatus.CONFIRMED
        assert s.processor.handle_weight(event) == []
        assert s.processor.handle_vision(candidates[0]) == []
    assert s.processor.cart.quantity_of(MILO) == 1
    assert s.processor.cart.quantity_of(PEPSI) == 0
    assert s.processor.cart.uncertain_events == 0
    assert s.vision.state.status == "door_open"
    assert len(s.sent) == 3


def test_pepsi_return_before_first_cart_update_uses_confirmed_not_partial_camera_counts(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    # Both products left the shelf (-525), but Pepsi is back by the camera burst.
    s.submit("shelf_1", -525)
    results = s.commit(s.complete({MILO: 1, PEPSI: 2}))
    assert {result.sku_id: result.quantity for result in results} == {MILO: 1, PEPSI: 1}
    assert s.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    # The later independent stable +335g return is still required to remove Pepsi.
    s.submit("shelf_1", 335)
    returned, = s.commit(s.complete({MILO: 1, PEPSI: 2}))
    assert returned.status == FusionStatus.CONFIRMED and returned.sku_id == PEPSI
    assert s.processor.cart.quantity_of(MILO) == 1
    assert s.processor.cart.quantity_of(PEPSI) == 0
    assert s.processor.cart.uncertain_events == 0
    assert s.vision.state.status == "door_open"


def test_queued_same_shelf_results_wait_for_previous_ledger_ack(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    s.jobs[-1][2].set_result(s.inventory("shelf_1", {MILO: 1, PEPSI: 2}))
    s.submit("shelf_1", -335)
    s.jobs[-1][2].set_result(s.inventory("shelf_1", {MILO: 1, PEPSI: 1}))
    first, = s.vision.poll_interactions()
    assert s.vision.poll_interactions() == []  # Do not consume event two against an uncommitted anchor.
    s.commit([first])
    second, = s.vision.poll_interactions()
    s.commit([second])
    assert s.processor.cart.total_quantity == 2 and s.processor.cart.uncertain_events == 0


def test_overlapping_bursts_reconcile_two_real_weights_against_one_inventory(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    first, = s.complete({MILO: 1, PEPSI: 1})  # Vision already sees the later Pepsi removal.
    s.commit([first])
    assert s.processor.cart.uncertain_events == 1 and s.processor.cart.total_quantity == 0
    s.submit("shelf_1", -335)
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    s.commit(s.complete({MILO: 1, PEPSI: 1}))
    assert s.processor.cart.quantity_of(MILO) == s.processor.cart.quantity_of(PEPSI) == 1
    assert s.processor.cart.uncertain_events == 0
    assert s.ledger.list_session("shop", status=FusionStatus.UNRESOLVED) == []
    assert s.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 1}
    assert len(s.sent) == 2


@pytest.mark.parametrize("commit_before_restart", [False, True])
def test_restart_preserves_confirmed_anchor_and_never_double_adds(tmp_path, commit_before_restart):
    s = Shop(tmp_path / "ledger.db")
    event = s.submit("shelf_1", -190)
    candidate, = s.complete({MILO: 1, PEPSI: 2})
    if commit_before_restart:
        s.processor.handle_vision(candidate)  # Simulate crash before acknowledge.
    s.processor.start_session("shop")
    s.jobs.clear()
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    if not commit_before_restart:
        s.commit(s.vision.poll_interactions())
    assert s.vision.state.current["shelf_1"].counts == {MILO: 1, PEPSI: 2}
    assert s.processor.cart.quantity_of(MILO) == 1
    assert s.processor.handle_weight(event) == []
    assert len(s.sent) == 1


def test_restart_repairs_legacy_zero_reference_using_baseline_and_ledger(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_2", -54)
    pickup, = s.commit(s.complete({**s.stock["shelf_2"], POCKY: 0}))
    assert pickup.status == FusionStatus.CONFIRMED
    assert s.processor.cart.quantity_of(POCKY) == 1
    persisted = s.ledger.load_vision_state("shop")
    poisoned = dict(persisted.current)
    poisoned["shelf_2"] = s.inventory("shelf_2", {sku: 0 for sku in s.stock["shelf_2"]}).to_dict()
    s.ledger.save_vision_state("shop", status=persisted.status, baseline=persisted.baseline, current=poisoned)
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    assert s.vision.state.current["shelf_2"].counts == {**s.stock["shelf_2"], POCKY: 0}
    s.submit("shelf_2", 54)
    s.commit(s.complete(s.stock["shelf_2"]))
    assert s.processor.cart.total_quantity == 0


def test_real_75g_return_does_not_confirm_phantom_milo_pocky_th_bundle(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_2", 75)
    observed = {MILO: 1, NABATI: 0, POCKY: 1, TH: 1}
    assert s.complete(observed) == []
    results = s.commit(s.complete(observed))
    assert results[0].status == FusionStatus.UNRESOLVED
    assert s.processor.cart.total_quantity == 0
    assert s.vision.state.current["shelf_2"].counts == s.stock["shelf_2"]
    assert s.sent == []


def test_realtime_catchup_never_accepts_partial_zero_inventory_correction(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    assert s.complete({MILO: 0, PEPSI: 0}) == []
    results = s.commit(s.complete({MILO: 0, PEPSI: 0}))
    assert all(result.status == FusionStatus.UNRESOLVED for result in results)
    assert s.processor.cart.total_quantity == 0
    assert s.sent == []


@pytest.mark.parametrize("stale", [False, True])
def test_catchup_rejects_ambiguous_and_stale_weight_evidence(tmp_path, stale):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    s.commit(s.complete({MILO: 1, PEPSI: 1}))
    if stale:
        with s.ledger._connect() as connection:
            connection.execute("UPDATE fusion_event_ledger SET timestamp_monotonic = timestamp_monotonic - 10")
    s.submit("shelf_1", -335 if stale else -250)  # 250 does not match the remaining Pepsi.
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    results = s.commit(s.complete({MILO: 1, PEPSI: 1}))
    assert all(result.status == FusionStatus.UNRESOLVED for result in results)
    assert s.processor.cart.total_quantity == 0
    assert s.processor.cart.uncertain_events == 2


def test_restart_between_unresolved_commit_and_catchup_recovers_without_duplicate_delivery(tmp_path):
    s = Shop(tmp_path / "ledger.db")
    s.submit("shelf_1", -190)
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    s.commit(s.complete({MILO: 1, PEPSI: 1}))
    s.submit("shelf_1", -335)
    assert s.complete({MILO: 1, PEPSI: 1}) == []
    candidate, = s.complete({MILO: 1, PEPSI: 1})
    s.processor.handle_vision(candidate)  # Crash after ledger-owned unresolved, before catch-up.
    s.processor.start_session("shop")
    s.jobs.clear()
    s.vision = s.coordinator()
    assert s.vision.start_session("shop")
    candidates = s.vision.poll_interactions()
    assert len(candidates) == 1 and s.jobs == []
    s.commit(candidates)
    assert s.processor.cart.total_quantity == 2 and s.processor.cart.uncertain_events == 0
    assert len(s.sent) == 2
    s.processor.start_session("shop")
    s.vision.start_session("shop")
    assert s.vision.poll_interactions() == []
    assert s.processor.cart.total_quantity == 2 and len(s.sent) == 2


def test_controller_queues_corrected_snapshot_and_wakes_sync_before_door_close(tmp_path):
    from dataclasses import replace
    from config import load_settings
    from models import HardwareStatus, SessionContext
    from session_context import SessionContextStore
    from session_controller import SessionController
    from telemetry_service import TelemetryService

    s = Shop(tmp_path / "ledger.db")
    snapshots, wakes = [], []
    settings = replace(load_settings(str(tmp_path / "absent.env")), active_shelves=("shelf_1", "shelf_2"))
    backend = SimpleNamespace(send_hardware_status=lambda *args: True, send_weight_telemetry=lambda *args: True,
                              send_temp_cart_snapshot=lambda **kw: snapshots.append(kw["payload"]) or True)
    controller = SessionController.__new__(SessionController)
    controller._settings, controller._cart = settings, s.processor.cart
    controller._sessions = SessionContextStore()
    controller._sessions.start(SessionContext("shop", "S", "cabinet", "CAB-DEMO-001", None, "shopping"))
    controller._hardware = HardwareStatus(cabinet_code="CAB-DEMO-001", cabinet_id="cabinet", device_code="PI")
    controller._telemetry = TelemetryService(settings, backend, cart_ready=s.processor.prepare_cart_delivery)
    controller._wake_backend_sync = lambda: wakes.append(True)
    controller._pending_baseline_unlock = None
    controller._edge_event_processor, controller._shelf_vision = s.processor, s.vision
    for delta in (-190, -335):
        s.submit("shelf_1", delta)
        assert s.complete({MILO: 1, PEPSI: 1}) == []
        shelf, _, future = s.jobs[-1]
        future.set_result(s.inventory(shelf, {MILO: 1, PEPSI: 1}))
        controller._advance_vision_workflow()
    assert controller.session.door_closed_at is None
    assert snapshots[-1]["total_quantity"] == 2
    assert s.processor.cart.uncertain_events == 0
    assert snapshots[-1]["snapshot_version"].endswith(":0")
    assert {item["sku"]: item["quantity"] for item in snapshots[-1]["items"]} == {MILO: 1, PEPSI: 1}
    assert len(wakes) == len(snapshots) == 2
    assert len(s.sent) == 2
