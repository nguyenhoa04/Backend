from __future__ import annotations

import importlib.util
import logging
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from camera_pipeline import CapturedFrame, ShelfCameraManager, UsbCameraFrameSource
from config import load_settings
from inference_scheduler import FrameInferenceTiming, InferenceJob, InferenceWorker, ModelDetection
from product_catalog import load_default_catalog
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_shelf_configuration as load_default_shelf_configuration


@pytest.mark.parametrize("accepted,actual", [
    (True, (320, 240, 30)),
    (True, (640, 480, 15)),
    (False, (320, 240, 30)),
])
def test_usb_requests_v4l2_mode_and_logs_driver_configuration(monkeypatch, caplog, accepted, actual):
    cv2 = ModuleType("cv2")
    for index, name in enumerate(("CAP_V4L2", "CAP_PROP_FRAME_WIDTH", "CAP_PROP_FRAME_HEIGHT",
                                  "CAP_PROP_FPS", "CAP_PROP_BUFFERSIZE")):
        setattr(cv2, name, index)
    capture = Mock()
    capture.isOpened.return_value = True
    capture.set.return_value = accepted
    capture.get.side_effect = actual
    cv2.VideoCapture = Mock(return_value=capture)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    source = UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1")
    source._capture_loop = Mock()  # Hardware-free startup, no read-loop races.
    caplog.set_level(logging.INFO)
    try:
        source.start()
        cv2.VideoCapture.assert_called_once_with("/dev/video0", cv2.CAP_V4L2)
        assert capture.set.call_args_list == [
            ((cv2.CAP_PROP_FRAME_WIDTH, 320),),
            ((cv2.CAP_PROP_FRAME_HEIGHT, 240),),
            ((cv2.CAP_PROP_FPS, 30),),
            ((cv2.CAP_PROP_BUFFERSIZE, 1),),
        ]
        assert capture.get.call_args_list == [
            ((cv2.CAP_PROP_FRAME_WIDTH,),), ((cv2.CAP_PROP_FRAME_HEIGHT,),), ((cv2.CAP_PROP_FPS,),),
        ]
        assert (f"CAMERA_CONFIG shelf=shelf_1 requested=320x240@30 "
                f"actual={actual[0]}x{actual[1]}@{actual[2]}") in caplog.text
        assert ("CAMERA_CONFIG_NOT_ACCEPTED" in caplog.text) == (not accepted or actual != (320, 240, 30))
    finally:
        source.stop()
    capture.release.assert_called_once()


@pytest.mark.parametrize("shelf_id", ["shelf_1", "shelf_2"])
def test_per_shelf_usb_mode_environment_reaches_camera(monkeypatch, tmp_path, shelf_id):
    monkeypatch.setenv("ACTIVE_SHELVES", shelf_id)
    for name, value in {"TYPE": "usb", "SOURCE": "/dev/video9", "WIDTH": "640",
                        "HEIGHT": "480", "FPS": "15"}.items():
        monkeypatch.setenv(f"{shelf_id.upper()}_CAMERA_{name}", value)
    spec = importlib.util.spec_from_file_location(
        "gateway_camera_app", Path(__file__).resolve().parents[1] / "app.py"
    )
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    factory = Mock(return_value=object())
    monkeypatch.setattr(app, "UsbCameraFrameSource", factory)
    settings = load_settings(str(tmp_path / "absent.env"))
    assert app.build_camera_manager(settings).shelf_ids == (shelf_id,)
    factory.assert_called_once_with("/dev/video9", shelf_id=shelf_id, width=640, height=480, fps=15)
    assert settings.vision_baseline_frames == settings.vision_final_frames == 3


def test_latest_frame_shared_read_only_and_survives_slot_replacement():
    np = pytest.importorskip("numpy")
    source = UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1")
    manager = ShelfCameraManager({"shelf_1": source})
    image = np.full((240, 320, 3), 7, dtype=np.uint8)
    source.buffer.publish(CapturedFrame(1, time.monotonic(), image))
    held = manager.latest_after("shelf_1", 0, timeout_seconds=0)
    assert held.image is image  # No full-frame copy in the inference path.
    assert not held.image.flags.writeable
    with pytest.raises(ValueError):
        held.image[0, 0] = 9
    writable = source.buffer.latest_after(0, timeout_seconds=0, copy_image=True)
    writable.image[0, 0] = 9
    assert np.all(held.image == 7)
    source.buffer.publish(CapturedFrame(2, time.monotonic(), np.zeros_like(image)))
    assert manager.latest_after("shelf_1", 1, timeout_seconds=0).frame_seq == 2
    assert np.all(held.image == 7)


def test_usb_capture_keeps_bgr_to_rgb_conversion_without_frame_copy():
    np = pytest.importorskip("numpy")
    bgr = np.full((240, 320, 3), [10, 20, 200], dtype=np.uint8)
    source = UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1")
    def read():
        source._stop_event.set()  # Capture one owned array, then stop.
        return True, bgr
    source._capture = SimpleNamespace(read=read)
    source._capture_loop()
    frame = source.buffer.latest_after(0, timeout_seconds=0)
    assert np.shares_memory(frame.image, bgr)
    assert frame.image.shape == (240, 320, 3)
    assert frame.image.dtype == np.uint8
    assert not frame.image.flags.writeable
    np.testing.assert_array_equal(frame.image[0, 0], [200, 20, 10])


@pytest.mark.parametrize("available", [True, False])
def test_inference_job_timing_separates_wait_preprocessing_and_model(monkeypatch, caplog, available):
    import inference_scheduler
    shelves = load_default_shelf_configuration()
    cameras = SimpleNamespace(
        latest_sequence=lambda shelf: 0,
        latest_after=lambda *args, **kwargs: CapturedFrame(1, 10.06, "frame") if available else None,
    )
    engine = SimpleNamespace(
        infer=lambda image: [ModelDetection("pocky", .95)],
        last_timing=FrameInferenceTiming(preprocess_seconds=.012, inference_seconds=.034),
    )
    worker = InferenceWorker(cameras=cameras, catalog=load_default_catalog(shelves),
                             shelves=shelves, engine_factory=lambda: engine)
    worker._engine = engine
    monotonic = Mock(side_effect=[10.05, 10.1, 10.2])
    perf_counter = Mock(side_effect=[1, 1.010, 2, 2.046])
    monkeypatch.setattr(inference_scheduler, "time", SimpleNamespace(
        monotonic=monotonic, perf_counter=perf_counter,
    ))
    caplog.set_level(logging.INFO)
    result = worker._execute(InferenceJob("shelf_1", "interaction", 1, 10))
    assert result.valid is available
    assert "INFERENCE_TIMING shelf=shelf_1 purpose=interaction capture_wait_ms=10.00" in caplog.text
    assert "total_ms=200.00" in caplog.text
    assert "queue_wait_ms=50.00 requested_frames=1" in caplog.text
    if available:
        assert result.counts["pocky_strawberry_38g"] == 1
        assert "preprocess_ms=12.00 inference_ms=34.00" in caplog.text
        assert "frames=1 " in caplog.text
    else:
        assert result.invalid_reason == "insufficient_fresh_frames"
        assert "preprocess_ms=0.00 inference_ms=0.00" in caplog.text
        assert "frames=0 " in caplog.text


def test_job_uses_post_submission_frame_already_captured_while_queued():
    from inference_scheduler import InferenceJob
    shelves = load_default_shelf_configuration()
    source = UsbCameraFrameSource('/dev/video0', shelf_id='shelf_1')
    manager = ShelfCameraManager({'shelf_1': source})
    source.buffer.publish(CapturedFrame(1, 10, 'before'))
    engine = SimpleNamespace(infer=lambda image: [ModelDetection('pocky', .95)], close=lambda: None)
    worker = InferenceWorker(cameras=manager, catalog=load_default_catalog(shelves), shelves=shelves,
                             engine_factory=lambda: engine, frame_timeout_seconds=.01)
    worker._engine = engine
    requested = 10.1
    source.buffer.publish(CapturedFrame(2, 10.2, 'while-queued'))
    result = worker._execute(InferenceJob('shelf_1', 'interaction', 1, requested, onset_id='o', after_frame_sequence=1))
    assert result.valid and result.frame_sequences == (2,) and result.onset_id == 'o'
    assert result.latency_trace['capture_wait_ms'] < 10


@pytest.mark.parametrize('case,frames', [('agree', 2), ('low_confidence', 3), ('unknown', 3), ('wrong_shelf', 3), ('disagree', 3)])
def test_multiframe_early_exit_keeps_confidence_and_shelf_safety(case, frames):
    shelves = load_default_shelf_configuration()
    index = 0
    def latest(*args, **kwargs):
        nonlocal index
        index += 1
        return CapturedFrame(index, 10.1 + index * .01, index)
    def infer(image):
        label = 'milo' if case == 'wrong_shelf' else 'unknown-label' if case == 'unknown' else 'pocky'
        if case == 'disagree' and image == 1:
            return []
        return [ModelDetection(label, .5 if case == 'low_confidence' else .95)]
    cameras = SimpleNamespace(latest_sequence=lambda shelf: 0, latest_after=latest)
    engine = SimpleNamespace(infer=infer, close=lambda: None)
    worker = InferenceWorker(cameras=cameras, catalog=load_default_catalog(shelves), shelves=shelves,
                             engine_factory=lambda: engine, min_vision_confidence=.8)
    worker._engine = engine
    result = worker._execute(InferenceJob('shelf_1', 'interaction', 3, 10))
    assert len(result.frame_sequences) == frames
    if case == 'unknown':
        assert not result.valid
