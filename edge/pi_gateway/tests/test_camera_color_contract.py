import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from camera_pipeline import CapturedFrame, Picamera2FrameSource, ShelfCameraManager, _normalize_picamera2_rgb
from config import load_settings


np = pytest.importorskip("numpy")
ROOT = Path(__file__).resolve().parents[3]


def test_picamera_native_rgb888_normalized_once_and_owns_contiguous_rgb():
    # Include row padding to exercise non-contiguous native capture as well.
    backing = np.full((2, 4, 3), [10, 20, 200], dtype=np.uint8)
    native = backing[:, :3]
    source = Picamera2FrameSource(0, shelf_id="shelf_2")
    def capture_array(stream):
        assert stream == "main"
        source._stop_event.set()
        return native
    source._camera = SimpleNamespace(capture_array=capture_array)
    source._capture_loop()
    frame = source.buffer.latest_after(0, timeout_seconds=0)
    assert frame.image.dtype == np.uint8
    assert frame.image.shape == (2, 3, 3)
    assert frame.image.flags.c_contiguous
    assert not frame.image.flags.writeable
    assert not np.shares_memory(frame.image, native)
    np.testing.assert_array_equal(frame.image, np.broadcast_to([200, 20, 10], frame.image.shape))
    native[:] = 0  # A later native-buffer change cannot corrupt the published RGB.
    np.testing.assert_array_equal(frame.image[0, 0], [200, 20, 10])


@pytest.mark.parametrize("image", [
    None, np.zeros((2, 3), dtype=np.uint8), np.zeros((2, 3, 4), dtype=np.uint8),
    np.zeros((2, 3, 3), dtype=np.float32), np.zeros((0, 3, 3), dtype=np.uint8),
])
def test_picamera_rejects_wrong_native_contract(image):
    with pytest.raises(ValueError, match="nonempty uint8 HxWx3"):
        _normalize_picamera2_rgb(image)


def test_invalid_picamera_frame_is_logged_and_not_published(caplog):
    source = Picamera2FrameSource(0, shelf_id="shelf_2")
    source._camera = SimpleNamespace(capture_array=lambda stream: np.zeros((2, 3, 4), dtype=np.uint8))
    source._capture_loop()
    assert source.buffer.latest_sequence == 0
    assert source.buffer.latest_after(0, timeout_seconds=0) is None
    assert "Picamera2 capture failed | shelf=shelf_2" in caplog.text


@pytest.fixture
def diagnostic():
    spec = importlib.util.spec_from_file_location("shelf_camera_diagnostic", ROOT / "scripts/test_shelf_camera.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("shelf_id", ["shelf_1", "shelf_2"])
@pytest.mark.parametrize("extension", ["png", "jpg"])
def test_diagnostic_saves_exact_production_rgb_and_cleans_up(
    diagnostic, monkeypatch, tmp_path, capsys, shelf_id, extension,
):
    Image = pytest.importorskip("PIL.Image")
    from inference_scheduler import EdgeImpulseInferenceEngine
    monkeypatch.setattr(EdgeImpulseInferenceEngine, "__init__", Mock(side_effect=AssertionError("No EIM in diagnostic")))
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1,shelf_2")
    settings = load_settings(str(tmp_path / "absent.env"))
    rgb = _normalize_picamera2_rgb(np.full((16, 24, 3), [10, 20, 200], dtype=np.uint8))
    rgb.setflags(write=False)
    frame = CapturedFrame(8, 100, rgb)
    cameras = Mock()
    cameras.latest_sequence.return_value = 7
    cameras.latest_after.return_value = frame
    factory = Mock(return_value=cameras)
    monkeypatch.setattr(diagnostic, "build_camera_manager", factory)
    warmup = Mock()
    monkeypatch.setattr(diagnostic.time, "sleep", warmup)
    output = tmp_path / f"{shelf_id}.{extension}"
    assert diagnostic.capture_shelf(settings, shelf_id, output) is frame
    assert factory.call_args.args[0].active_shelves == (shelf_id,)
    cameras.start.assert_called_once()
    cameras.latest_after.assert_called_once_with(shelf_id, 7, timeout_seconds=5.0)
    cameras.stop.assert_called_once()
    warmup.assert_called_once_with(2.0)
    with Image.open(output) as saved:
        actual = np.asarray(saved)
        assert saved.mode == "RGB" and actual.shape == rgb.shape
        if extension == "png":
            np.testing.assert_array_equal(actual, rgb)
        else:
            # JPEG is lossy, but must not swap the asymmetric red/blue values.
            assert np.max(np.abs(actual.astype(int) - rgb.astype(int))) <= 2
    assert f"CAMERA_TEST shelf={shelf_id} shape=(16, 24, 3) dtype=uint8 color_space=RGB output={output}" in capsys.readouterr().out
    EdgeImpulseInferenceEngine.__init__.assert_not_called()


def test_diagnostic_uses_production_factory(diagnostic, monkeypatch, tmp_path):
    # The real factory must choose the same types/IDs as gateway startup.
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1,shelf_2")
    monkeypatch.setenv("SHELF_1_CAMERA_TYPE", "usb")
    monkeypatch.setenv("SHELF_1_CAMERA_SOURCE", "/dev/video0")
    monkeypatch.setenv("SHELF_2_CAMERA_TYPE", "picamera2")
    monkeypatch.setenv("SHELF_2_CAMERA_ID", "0")
    from camera_pipeline import UsbCameraFrameSource
    settings = load_settings(str(tmp_path / "absent.env"))
    cameras = diagnostic.build_camera_manager(settings)
    assert isinstance(cameras, ShelfCameraManager)
    assert isinstance(cameras._sources["shelf_1"], UsbCameraFrameSource)
    assert isinstance(cameras._sources["shelf_2"], Picamera2FrameSource)
    assert cameras._sources["shelf_2"]._camera_id == 0


@pytest.mark.parametrize("failure", ["timeout", "save", "start"])
def test_diagnostic_failure_stops_cameras(diagnostic, monkeypatch, tmp_path, failure):
    pytest.importorskip("PIL.Image")
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_2")
    settings = load_settings(str(tmp_path / "absent.env"))
    cameras = Mock()
    cameras.latest_sequence.return_value = 1
    cameras.latest_after.return_value = None
    if failure == "start":
        cameras.start.side_effect = RuntimeError("start failed")
    output = tmp_path / "out.jpg"
    if failure == "save":
        output.mkdir()
        cameras.latest_after.return_value = CapturedFrame(2, 100, np.zeros((2, 3, 3), dtype=np.uint8))
    monkeypatch.setattr(diagnostic, "build_camera_manager", lambda settings: cameras)
    with pytest.raises((RuntimeError, OSError)):
        diagnostic.capture_shelf(settings, "shelf_2", output, warmup_seconds=0)
    cameras.stop.assert_called_once()


def test_diagnostic_does_not_initialize_inactive_shelf(diagnostic, monkeypatch, tmp_path):
    pytest.importorskip("PIL.Image")
    monkeypatch.setenv("ACTIVE_SHELVES", "shelf_1")
    factory = Mock()
    monkeypatch.setattr(diagnostic, "build_camera_manager", factory)
    with pytest.raises(ValueError, match="not configured in ACTIVE_SHELVES"):
        diagnostic.capture_shelf(load_settings(str(tmp_path / "absent.env")), "shelf_2", tmp_path / "out.jpg")
    factory.assert_not_called()
