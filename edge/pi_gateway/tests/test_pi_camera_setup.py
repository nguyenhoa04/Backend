from concurrent.futures import Future
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from camera_pipeline import Picamera2FrameSource, ShelfCameraManager, UsbCameraFrameSource
from config import load_settings
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import SessionContext, ShelfInventory
from picamera2_support import preflight_picamera2
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from shelf_config import ShelfConfiguration, load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


ROOT = Path(__file__).resolve().parents[3]
STOCK = {
    "shelf_1": {"milo_180ml": 2, "pepsi_can_330ml": 2},
    "shelf_2": {"pocky_strawberry_38g": 1, "nabati_cheese_50g": 1},
}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_default_two_camera_mapping_and_example_config(monkeypatch, tmp_path):
    for key in ("ACTIVE_SHELVES", "SHELF_1_CAMERA_TYPE", "SHELF_1_CAMERA_SOURCE",
                "SHELF_2_CAMERA_TYPE", "SHELF_2_CAMERA_ID"):
        monkeypatch.delenv(key, raising=False)
    settings = load_settings(str(tmp_path / "absent.env"))
    assert settings.active_shelves == ("shelf_1", "shelf_2")
    app = load_module("pi_camera_app", ROOT / "edge/pi_gateway/app.py")
    usb, pi = Mock(return_value=object()), Mock(return_value=object())
    monkeypatch.setattr(app, "UsbCameraFrameSource", usb)
    monkeypatch.setattr(app, "Picamera2FrameSource", pi)
    assert app.build_camera_manager(settings).shelf_ids == ("shelf_1", "shelf_2")
    usb.assert_called_once_with("/dev/video0", shelf_id="shelf_1", width=320, height=240, fps=30)
    pi.assert_called_once_with(0, shelf_id="shelf_2")
    from dotenv import dotenv_values
    env = dotenv_values(ROOT / "edge/pi_gateway/.env.example")
    assert env["ACTIVE_SHELVES"] == "shelf_1,shelf_2"
    assert env["SHELF_1_CAMERA_TYPE"] == "usb"
    assert env["SHELF_1_CAMERA_SOURCE"] == "/dev/video0"
    assert env["SHELF_2_CAMERA_TYPE"] == "picamera2"
    assert env["SHELF_2_CAMERA_ID"] == "0"


def fake_pi(monkeypatch, *, cameras=None, fail=None):
    np = pytest.importorskip("numpy")
    instances = []

    class Camera:
        @staticmethod
        def global_camera_info():
            return cameras if cameras is not None else [{"Model": "imx708_wide", "Id": "/base/i2c/imx708", "Num": 3}]

        def __init__(self, camera_id):
            self.camera_id = camera_id
            self.stopped = threading.Event()
            self.started = False
            self.closed = 0
            instances.append(self)

        def create_video_configuration(self, **kwargs):
            return kwargs

        def configure(self, configuration):
            self.configuration = configuration
            if fail == "configure":
                raise RuntimeError("configured failure")

        def start(self):
            if fail == "start":
                raise RuntimeError("configured failure")
            self.started = True

        def capture_array(self, stream):
            assert stream == "main"
            self.stopped.wait(.005)
            return np.full((240, 320, 3), [10, 20, 200], dtype=np.uint8)

        def stop(self):
            self.started = False
            self.stopped.set()

        def close(self):
            self.stopped.set()
            self.closed += 1

    monkeypatch.setitem(sys.modules, "picamera2", SimpleNamespace(Picamera2=Camera))
    return Camera, instances


def fake_usb(monkeypatch):
    np = pytest.importorskip("numpy")
    capture = Mock()
    stopped = threading.Event()
    capture.isOpened.return_value = True
    capture.set.return_value = True
    capture.get.side_effect = lambda prop: {1: 320, 2: 240, 3: 30}[prop]
    def read():
        stopped.wait(.005)
        return (False, None) if stopped.is_set() else (True, np.zeros((240, 320, 3), dtype=np.uint8))
    capture.read.side_effect = read
    capture.release.side_effect = stopped.set
    cv2 = SimpleNamespace(
        VideoCapture=Mock(return_value=capture), CAP_V4L2=0,
        CAP_PROP_FRAME_WIDTH=1, CAP_PROP_FRAME_HEIGHT=2, CAP_PROP_FPS=3, CAP_PROP_BUFFERSIZE=4,
    )
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    return capture, cv2


def test_picamera_missing_is_actionable_and_never_falls_back_to_usb(monkeypatch):
    monkeypatch.setitem(sys.modules, "picamera2", None)
    _, cv2 = fake_usb(monkeypatch)
    source = Picamera2FrameSource(0, shelf_id="shelf_2")
    with pytest.raises(RuntimeError, match="sudo apt install python3-picamera2") as error:
        source.start()
    assert "--system-site-packages" in str(error.value)
    assert "shelf=shelf_2" in str(error.value)
    cv2.VideoCapture.assert_not_called()


@pytest.mark.parametrize("camera_id,cameras", [(-1, [{"Model": "imx708_wide"}]), (1, [{"Model": "imx708_wide"}]), (0, [])])
def test_picamera_preflight_rejects_missing_index_before_acquiring_camera(monkeypatch, camera_id, cameras):
    _, instances = fake_pi(monkeypatch, cameras=cameras)
    with pytest.raises(RuntimeError, match="rpicam-hello --list-cameras"):
        preflight_picamera2("shelf_2", camera_id)
    assert instances == []


def test_picamera_preflight_rejects_usb_device_when_csi_is_absent(monkeypatch):
    fake_pi(monkeypatch, cameras=[{"Model": "C270", "Id": "/base/usb/camera"}])
    with pytest.raises(RuntimeError, match="not the configured CSI camera"):
        preflight_picamera2("shelf_2", 0)


def test_both_sources_capture_concurrently_select_public_camera_zero_and_stop(monkeypatch, caplog):
    _, instances = fake_pi(monkeypatch)
    capture, cv2 = fake_usb(monkeypatch)
    sources = {"shelf_1": UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1"),
               "shelf_2": Picamera2FrameSource(0, shelf_id="shelf_2")}
    manager = ShelfCameraManager(sources)
    caplog.set_level("INFO")
    try:
        manager.start()
        assert all(source._thread.is_alive() for source in sources.values())
        for shelf_id in sources:
            assert manager.latest_after(shelf_id, 0, timeout_seconds=1) is not None
        import numpy as np
        pi_frame = manager.latest_after("shelf_2", 0, timeout_seconds=1)
        assert pi_frame.image.dtype == np.uint8
        assert pi_frame.image.shape == (240, 320, 3)
        assert pi_frame.image.flags.c_contiguous
        assert not pi_frame.image.flags.writeable
        np.testing.assert_array_equal(pi_frame.image[0, 0], [200, 20, 10])
        assert instances[0].camera_id == 0  # Public index, not the internal libcamera Num=3.
        assert instances[0].configuration == {"main": {"format": "RGB888"}, "controls": {"FrameRate": 30}}
        cv2.VideoCapture.assert_called_once_with("/dev/video0", cv2.CAP_V4L2)
        assert "PICAMERA2_AVAILABLE shelf=shelf_2 camera_id=0 model=imx708_wide" in caplog.text
        assert "CAMERA_CONFIG shelf=shelf_1 type=usb source=/dev/video0" in caplog.text
        assert "CAMERA_CONFIG shelf=shelf_2 type=picamera2 camera_id=0 model=imx708_wide" in caplog.text
        assert "format=RGB888 native_order=BGR published_order=RGB" in caplog.text
    finally:
        manager.stop()
        manager.stop()  # Safe even if app finally runs after startup rollback.
    assert all(not source._thread.is_alive() for source in sources.values())
    capture.release.assert_called_once()
    assert instances[0].closed == 1


@pytest.mark.parametrize("failure", ["missing", "configure", "start"])
def test_second_camera_start_failure_cleans_up_first_and_partial_second(monkeypatch, failure):
    if failure == "missing":
        monkeypatch.setitem(sys.modules, "picamera2", None)
        instances = []
    else:
        _, instances = fake_pi(monkeypatch, fail=failure)
    capture, _ = fake_usb(monkeypatch)
    usb = UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1")
    pi = Picamera2FrameSource(0, shelf_id="shelf_2")
    manager = ShelfCameraManager({"shelf_1": usb, "shelf_2": pi})
    with pytest.raises(RuntimeError):
        manager.start()
    manager.stop()
    capture.release.assert_called_once()
    assert not usb._thread.is_alive()
    assert pi._camera is None
    assert all(camera.closed == 1 for camera in instances)


def test_demo_default_and_json_have_exact_stock_mapping_and_derived_weight():
    for shelves in (load_default_shelf_configuration(), ShelfConfiguration.from_json_file(str(ROOT / "edge/pi_gateway/shelf_config.example.json"))):
        assert {key: value.initial_quantities for key, value in shelves.shelves.items()} == STOCK
        for shelf_id, quantities in STOCK.items():
            assert set(shelves.expected_skus(shelf_id)) == set(quantities)
            assert all(shelves.shelf_for_sku(sku) == shelf_id for sku in quantities)
        assert shelves.shelves["shelf_1"].expected_initial_weight_g == 2 * 190 + 2 * 335 == 1050
        assert shelves.shelves["shelf_2"].expected_initial_weight_g == 48 + 52 == 100
        assert shelves.shelf_for_sku("th_true_milk_110ml") is None
    example = json.loads((ROOT / "edge/pi_gateway/shelf_config.example.json").read_text())
    assert all("expected_initial_weight_g" not in shelf for shelf in example["shelves"].values())
    assert example["transition_roi"] and example["gate_roi"]
    assert all(shelf["roi"] and shelf["product_zones"] for shelf in example["shelves"].values())
    assert {zone["sku_id"] for zone in example["shelves"]["shelf_2"]["product_zones"]} == set(STOCK["shelf_2"])
    roi_example = json.loads((ROOT / "edge/pi_gateway/ai_roi.example.json").read_text())
    for shelf, counts in STOCK.items():
        assert {zone["sku_id"] for zone in roi_example["shelves"][shelf]["product_zones"]} == set(counts)


@pytest.mark.parametrize("invalid_shelf", [None, "shelf_1", "shelf_2", "shelf_2_old_stock"])
def test_unlock_requires_stability_and_backend_matching_baseline_on_both_shelves(tmp_path, monkeypatch, caplog, invalid_shelf):
    caplog.set_level("INFO")
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1,shelf_2")
    settings = replace(load_settings(str(tmp_path / "absent.env")), background_sync_enabled=True)
    shelves = load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    processor = EdgeEventProcessor(
        fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
        ledger=ledger, reducer=TempCartReducer(catalog),
    )
    jobs = []
    def submit(shelf, *, purpose, frame_count):
        jobs.append((shelf, purpose, frame_count))
        counts = dict(STOCK[shelf])
        if shelf == invalid_shelf:
            counts[next(iter(counts))] = 0
        if shelf == "shelf_2" and invalid_shelf == "shelf_2_old_stock":
            counts["pocky_strawberry_38g"] = 2
        future = Future()
        future.set_result(ShelfInventory(shelf_id=shelf, counts=counts,
            confidences={sku: .95 for sku in counts}, captured_at_monotonic=time.monotonic(),
            frame_sequences=(1, 2, 3), valid=True))
        return future
    def backend_inventory():
        future = Future()
        future.set_result(STOCK)
        return future
    vision = ShelfVisionCoordinator(worker=SimpleNamespace(submit=submit), ledger=ledger, shelves=shelves,
        active_shelves=settings.active_shelves, burst_frames=1, baseline_frames=3, final_frames=3,
        inventory_provider=backend_inventory)
    detector = WeightEventDetector(WeightEventDetectorConfig(stable_window_size=2))
    commands = []
    controller = SessionController(settings=settings, catalog=catalog, backend=Mock(),
        bridge=SimpleNamespace(send_command=lambda command, **kwargs: commands.append(command) or True),
        edge_event_processor=processor, weight_event_detector=detector, shelf_vision=vision)
    controller._start_session_from_pending(SessionContext("session-1", "S1", "cabinet-1", "CAB-DEMO-001", None, "authorized"))
    now = time.monotonic()
    for sample in range(2):
        controller._handle_weight(shelves.shelves["shelf_1"].expected_initial_weight_g,
                                  shelf_id="shelf_1", timestamp_monotonic=now + sample * .1)
    controller._advance_vision_workflow()
    assert jobs == [] and commands == ["WEIGHT_SNAPSHOT"]  # A stable shelf_1 alone is insufficient.
    for sample in range(2):
        controller._handle_weight(shelves.shelves["shelf_2"].expected_initial_weight_g,
                                  shelf_id="shelf_2", timestamp_monotonic=now + sample * .1)
    controller._advance_vision_workflow()
    assert jobs == [("shelf_1", "baseline", 3), ("shelf_2", "baseline", 3)]
    assert ("UNLOCK" in commands) == (invalid_shelf is None)
    assert vision.state.baseline_valid == (invalid_shelf is None)
    assert processor.cart.total_quantity == 0
    assert ledger.list_session("session-1") == []  # Baselines never fabricate commerce.
    if invalid_shelf is None:
        assert vision.state.baseline["shelf_2"].counts == STOCK["shelf_2"]
        assert "BASELINE_INVENTORY_MATCH session=session-1 shelf=shelf_1" in caplog.text
        assert "BASELINE_INVENTORY_MATCH session=session-1 shelf=shelf_2" in caplog.text
    if invalid_shelf == "shelf_2_old_stock":
        assert "BASELINE_INVENTORY_MISMATCH session=session-1 shelf=shelf_2" in caplog.text
