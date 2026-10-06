from collections import deque
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import session_controller as controller_module
from config import load_settings
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import SessionContext, ShelfInventory
from product_catalog import PRODUCT_CATALOG, load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from shelf_config import ShelfConfiguration, load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


STOCK = {"milo_180ml": 2, "pepsi_can_330ml": 2}


def build_controller(tmp_path, monkeypatch, *, counts=None, valid=True, primary=1, shelves=None,
                     active_shelves=("shelf_1",)):
    monkeypatch.setenv("ACTIVE_SHELVES", ",".join(active_shelves))
    clock = [100.0]
    monkeypatch.setattr(controller_module.time, "monotonic", lambda: clock[0])
    settings = replace(
        load_settings(str(tmp_path / "absent.env")), background_sync_enabled=True,
        cabinet_id="cabinet-1", primary_shelf_id=primary,
        weight_stability_resample_seconds=.1,
    )
    shelves = shelves or load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    confirmed = []
    processor = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=ledger, reducer=TempCartReducer(catalog),
        on_confirmed=lambda *args: confirmed.append(args) or True,
    )
    jobs = []
    detected = [dict(STOCK if counts is None else counts)]
    stock = {shelf: {sku: shelves.shelves[shelf].initial_quantities.get(sku, 0)
                     for sku in shelves.expected_skus(shelf)} for shelf in active_shelves}
    detected_shelves = {shelf: dict(items) for shelf, items in stock.items()}
    def submit(shelf, *, purpose, frame_count):
        jobs.append((shelf, purpose, frame_count))
        result = Future()
        detected_counts = detected[0] if shelf == "shelf_1" else detected_shelves[shelf]
        result.set_result(ShelfInventory(
            shelf_id=shelf, counts=dict(detected_counts),
            confidences={sku: .95 for sku, quantity in detected_counts.items() if quantity},
            captured_at_monotonic=clock[0], frame_sequences=(1, 2, 3), valid=valid,
            invalid_reason=None if valid else "unstable_counts",
        ))
        return result
    def backend_inventory():
        future = Future()
        future.set_result(stock)
        return future
    vision = ShelfVisionCoordinator(
        worker=SimpleNamespace(submit=submit), ledger=ledger, shelves=shelves,
        active_shelves=settings.active_shelves, burst_frames=1,
        baseline_frames=settings.vision_baseline_frames, final_frames=settings.vision_final_frames,
        inventory_provider=backend_inventory,
    )
    detector = WeightEventDetector(WeightEventDetectorConfig(stable_window_size=5))
    commands, lines = [], deque()
    auto_snapshots = [False]
    snapshot_weights = {"shelf_1": 1050.0, "shelf_2": 239.0}
    def send_command(command, **kwargs):
        commands.append(command)
        if command == "WEIGHT_SNAPSHOT" and auto_snapshots[0]:
            lines.extend(f"{shelf.upper()}: TOTAL={weight}" for shelf, weight in snapshot_weights.items())
        return True
    bridge = SimpleNamespace(
        send_command=send_command,
        read_line=lambda: lines.popleft() if lines else None,
        read_available_line=lambda: lines.popleft() if lines else None,
    )
    backend = Mock()
    backend.send_device_event.return_value = True
    controller = SessionController(
        settings=settings, bridge=bridge, backend=backend, catalog=catalog,
        edge_event_processor=processor, weight_event_detector=detector, shelf_vision=vision,
    )
    controller._handle_heartbeat = lambda: None
    session = SessionContext("demo-session", "S1", "cabinet-1", "CAB-DEMO-001", None, "authorized")
    backend.create_session_from_qr.return_value = session
    return SimpleNamespace(**locals())


def quiet_polls(h, count=5):
    for _ in range(count):
        h.clock[0] += .11
        h.controller.poll_once()


def fresh_snapshot_polls(h, count=5):
    for _ in range(count):
        h.clock[0] += .16
        h.controller.poll_once()


@pytest.mark.parametrize("session_source", ["static_qr", "qr"])
@pytest.mark.parametrize("primary", [1, "1", " SHELF_1 "])
def test_snapshots_start_baseline_without_a_physical_weight_change(
    tmp_path, monkeypatch, caplog, session_source, primary,
):
    caplog.set_level("INFO")
    h = build_controller(tmp_path, monkeypatch, primary=primary)
    h.auto_snapshots[0] = True
    if session_source == "static_qr":
        h.controller._pending_unlock_result = h.session
        h.controller.poll_once()  # The real static-QR dispatch starts the session.
    else:
        assert h.controller.start_session_from_qr("qr-token")
    assert h.commands == ["WEIGHT_SNAPSHOT"]
    assert not h.detector.is_stable("shelf_1")
    assert h.jobs == []
    fresh_snapshot_polls(h, 4)
    assert not h.detector.is_stable("shelf_1")
    assert h.jobs == []
    fresh_snapshot_polls(h, 1)
    assert h.detector.is_stable("shelf_1")
    assert h.jobs == [("shelf_1", "baseline", 3)]
    assert h.commands == ["WEIGHT_SNAPSHOT"] * 5 + ["UNLOCK"]
    assert h.vision.state.baseline_valid
    assert h.vision.state.baseline["shelf_1"].counts == STOCK
    assert h.controller.session.door_closed_at is None
    assert h.processor.cart.total_quantity == 0
    assert h.confirmed == []
    assert h.ledger.list_session(h.session.session_id) == []
    assert "WEIGHT_EVENT id=" not in caplog.text
    assert "BASELINE_WEIGHT_READY shelf=shelf_1 samples=5" in caplog.text
    assert "WEIGHT_ONSET onset=" not in caplog.text
    assert "BASELINE_AUTO_TRIGGERED session=demo-session shelf=shelf_1" in caplog.text
    assert "BASELINE_INVENTORY_MATCH" in caplog.text
    assert "detected={'milo_180ml': 2, 'pepsi_can_330ml': 2}" in caplog.text


@pytest.mark.parametrize("counts,valid", [
    ({"milo_180ml": 0, "pepsi_can_330ml": 0}, True),
    ({"milo_180ml": 1, "pepsi_can_330ml": 2}, True),
    (STOCK, False),
])
def test_snapshot_prime_does_not_bypass_inventory_validation(tmp_path, monkeypatch, caplog, counts, valid):
    h = build_controller(tmp_path, monkeypatch, counts=counts, valid=valid)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    assert h.commands == ["WEIGHT_SNAPSHOT"] * 5
    assert h.vision.state.status == "baseline_invalid"
    assert not h.vision.state.baseline_valid
    assert h.controller._pending_baseline_unlock is not None
    assert h.confirmed == []
    assert h.processor.cart.total_quantity == 0
    assert h.ledger.list_session(h.session.session_id) == []
    if valid:
        assert "BASELINE_INVENTORY_MISMATCH" in caplog.text
        h.detected[0] = dict(STOCK)
        h.clock[0] += 1.1
        h.controller.poll_once()
        assert h.jobs == [("shelf_1", "baseline", 3)] * 2
        assert h.commands == ["WEIGHT_SNAPSHOT"] * 5 + ["UNLOCK"]


@pytest.mark.parametrize("weight", ["garbage", "nan", "inf", "-inf", None])
def test_invalid_status_weight_cannot_seed_stability(tmp_path, monkeypatch, weight):
    h = build_controller(tmp_path, monkeypatch)
    h.controller._start_session_from_pending(h.session)
    h.controller._apply_status_payload({"weight": weight})
    quiet_polls(h)
    assert h.controller._latest_shelf_weights == {}
    assert not h.detector.is_stable("shelf_1")
    assert h.jobs == []
    assert set(h.commands) == {"WEIGHT_SNAPSHOT"}


def test_inactive_primary_status_does_not_invent_an_active_shelf_reading(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch, primary=2)
    h.controller._start_session_from_pending(h.session)
    h.controller._apply_status_payload({"weight": "1050"})
    quiet_polls(h)
    assert h.controller._latest_shelf_weights == {}
    assert h.jobs == []


def test_default_and_example_layout_use_calibration_derived_seed_weight(monkeypatch):
    # A calibration change must update derived weight without editing a stale total.
    monkeypatch.setitem(PRODUCT_CATALOG["pepsi_can_330ml"], "unit_weight_grams", 337.0)
    default = load_default_shelf_configuration()
    example = ShelfConfiguration.from_json_file(str(Path(__file__).parents[1] / "shelf_config.example.json"))
    for shelves in (default, example):
        shelf = shelves.shelves["shelf_1"]
        assert set(shelf.expected_skus) == set(STOCK)
        assert shelf.initial_quantities == STOCK
        assert shelf.expected_initial_weight_g == 2 * (190 + 337)
        assert shelves.shelf_for_sku("milo_180ml") == "shelf_1"
        assert shelves.shelf_for_sku("pepsi_can_330ml") == "shelf_1"


def test_status_initialization_does_not_replace_recovered_session_baseline(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    recovered = ShelfVisionCoordinator(
        worker=Mock(), ledger=EventLedger(tmp_path / "ledger.db"), shelves=h.shelves,
        active_shelves=("shelf_1",), burst_frames=1, baseline_frames=3, final_frames=3,
    )
    assert recovered.start_session(h.session.session_id)
    assert recovered.state.baseline["shelf_1"].counts == STOCK
    assert not recovered.request_baseline()
