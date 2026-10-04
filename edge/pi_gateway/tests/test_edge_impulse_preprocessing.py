from __future__ import annotations

import sys
from types import ModuleType
from unittest.mock import Mock

import pytest

from inference_scheduler import EdgeImpulseInferenceEngine, ModelDetection


@pytest.fixture
def engine_factory(monkeypatch, tmp_path):
    model = tmp_path / "products.eim"
    model.touch()
    engines = []

    def create(parameters):
        runner = Mock()
        runner.init.return_value = {"model_parameters": parameters}
        runner.get_features_from_image.side_effect = lambda image: ([123], image)
        runner.classify.return_value = {"result": {"bounding_boxes": [
            {"label": "milo", "value": 0.952},
            {"label": "pepsi", "value": 0.91},
            {"label": "pocky", "value": 0.2},
        ]}}
        context = Mock()
        context.__enter__ = Mock(return_value=runner)
        context.__exit__ = Mock()
        image_module = ModuleType("edge_impulse_linux.image")
        image_module.ImageImpulseRunner = Mock(return_value=context)
        monkeypatch.setitem(sys.modules, "edge_impulse_linux", ModuleType("edge_impulse_linux"))
        monkeypatch.setitem(sys.modules, "edge_impulse_linux.image", image_module)
        engine = EdgeImpulseInferenceEngine(str(model), confidence_threshold=0.8)
        engines.append(engine)
        return engine, runner, image_module.ImageImpulseRunner

    yield create
    for engine in engines:
        engine.close()


@pytest.fixture
def np():
    # Image-processing dependencies are optional for backend-only development.
    # These tests exercise real arrays and resize operations when AI deps exist.
    pytest.importorskip("cv2")
    return pytest.importorskip("numpy")


def test_fit_longest_640x480_letterboxes_without_losing_edges(engine_factory, np):
    engine, runner, factory = engine_factory({
        "image_resize_mode": "fit-longest", "image_input_width": 320, "image_input_height": 320,
    })
    rgb = np.zeros((480, 640, 3), dtype=np.uint8)
    rgb[:, :320] = [250, 30, 10]
    rgb[:, 320:] = [10, 40, 240]
    original = rgb.copy()

    assert engine.infer(rgb) == [ModelDetection("milo", 0.952), ModelDetection("pepsi", 0.91)]
    actual = runner.get_features_from_image.call_args.args[0]
    assert actual.shape == (320, 320, 3)
    assert actual.dtype == rgb.dtype
    assert np.all(actual[:40] == 0)
    assert np.all(actual[280:] == 0)
    np.testing.assert_array_equal(actual[40:280, :160], np.broadcast_to([250, 30, 10], (240, 160, 3)))
    np.testing.assert_array_equal(actual[40:280, 160:], np.broadcast_to([10, 40, 240], (240, 160, 3)))
    np.testing.assert_array_equal(rgb, original)
    engine.infer(rgb)
    runner.init.assert_called_once()
    factory.assert_called_once()
    assert runner.classify.call_count == 2


def test_fit_longest_320x240_preserves_every_pixel_without_resize(engine_factory, np, monkeypatch):
    import cv2
    resize = Mock(side_effect=AssertionError("An already-scaled frame must not be resized"))
    monkeypatch.setattr(cv2, "resize", resize)
    engine, runner, _ = engine_factory({
        "image_resize_mode": "fit-longest", "image_input_width": 320, "image_input_height": 320,
    })
    # Distinct spatial values and reversed channel strides exercise geometry
    # and the USB BGR->RGB view without introducing another conversion.
    rgb = np.arange(240 * 320 * 3, dtype=np.uint8).reshape(240, 320, 3)[:, :, ::-1]
    original = rgb.copy()
    engine.infer(rgb)
    actual = runner.get_features_from_image.call_args.args[0]
    assert actual.shape == (320, 320, 3)
    assert actual.flags.c_contiguous
    assert np.all(actual[:40] == 0)
    assert np.all(actual[280:] == 0)
    np.testing.assert_array_equal(actual[40:280], original)
    np.testing.assert_array_equal(rgb, original)
    resize.assert_not_called()
    assert engine.last_timing.preprocess_seconds >= 0
    assert engine.last_timing.inference_seconds >= 0


@pytest.mark.parametrize("mode", ["fit-longest", "fit-shortest"])
def test_rgb_channel_view_is_contiguous_before_sdk(engine_factory, np, mode):
    engine, runner, _ = engine_factory({
        "image_resize_mode": mode, "image_input_width": 320, "image_input_height": 320,
    })
    rgb = np.full((320, 320, 3), [10, 20, 30], dtype=np.uint8)[:, :, ::-1]
    engine.infer(rgb)
    actual = runner.get_features_from_image.call_args.args[0]
    assert actual.flags.c_contiguous
    np.testing.assert_array_equal(actual, rgb)


@pytest.mark.parametrize("camera_type", ["usb", "picamera2"])
@pytest.mark.parametrize("mode", ["fit-longest", "fit-shortest"])
def test_production_camera_rgb_reaches_sdk_without_double_swap(engine_factory, np, camera_type, mode):
    from types import SimpleNamespace
    from camera_pipeline import Picamera2FrameSource, UsbCameraFrameSource

    native_bgr = np.full((240, 320, 3), [10, 20, 200], dtype=np.uint8)
    if camera_type == "usb":
        source = UsbCameraFrameSource("/dev/video0", shelf_id="shelf_1")
        def read():
            source._stop_event.set()
            return True, native_bgr
        source._capture = SimpleNamespace(read=read)
    else:
        source = Picamera2FrameSource(0, shelf_id="shelf_2")
        def capture_array(stream):
            assert stream == "main"
            source._stop_event.set()
            return native_bgr
        source._camera = SimpleNamespace(capture_array=capture_array)
    source._capture_loop()
    frame = source.buffer.latest_after(0, timeout_seconds=0)
    engine, runner, _ = engine_factory({
        "image_resize_mode": mode, "image_input_width": 320, "image_input_height": 320,
    })
    engine.infer(frame.image)
    actual = runner.get_features_from_image.call_args.args[0]
    assert actual.dtype == np.uint8
    assert actual.flags.c_contiguous
    if mode == "fit-longest":
        assert actual.shape == (320, 320, 3)
        assert np.all(actual[:40] == 0) and np.all(actual[280:] == 0)
        actual = actual[40:280]
    else:
        assert actual.shape == (240, 320, 3)
    np.testing.assert_array_equal(actual, np.broadcast_to([200, 20, 10], actual.shape))
    np.testing.assert_array_equal(native_bgr[0, 0], [10, 20, 200])


def test_engine_timing_separates_feature_preprocessing_from_classification(engine_factory, monkeypatch):
    import inference_scheduler
    engine, runner, _ = engine_factory({"image_resize_mode": "fit-shortest"})
    monkeypatch.setattr(inference_scheduler.time, "perf_counter", Mock(side_effect=[1, 1.012, 2, 2.034]))
    engine.infer(object())
    assert engine.last_timing.preprocess_seconds == pytest.approx(.012)
    assert engine.last_timing.inference_seconds == pytest.approx(.034)
    runner.classify.assert_called_once_with([123])


@pytest.mark.parametrize("input_size", [320, 640])
def test_fit_longest_square_input_has_no_padding(engine_factory, np, input_size):
    engine, runner, _ = engine_factory({
        "image_resize_mode": "fit-longest", "image_input_width": 320, "image_input_height": 320,
    })
    rgb = np.full((input_size, input_size, 3), [250, 30, 10], dtype=np.uint8)
    engine.infer(rgb)
    actual = runner.get_features_from_image.call_args.args[0]
    assert actual.shape == (320, 320, 3)
    np.testing.assert_array_equal(actual, np.broadcast_to([250, 30, 10], actual.shape))
    if input_size == 320:
        assert actual is rgb


@pytest.mark.parametrize("source_size,model_size,content_size", [
    ((640, 480), (400, 300), (400, 300)),
    ((640, 480), (400, 200), (267, 200)),
    ((480, 640), (320, 320), (240, 320)),
])
def test_fit_longest_uses_model_dimensions_and_centers_padding(
    engine_factory, np, source_size, model_size, content_size,
):
    width, height = source_size
    target_width, target_height = model_size
    content_width, content_height = content_size
    engine, runner, _ = engine_factory({
        "image_resize_mode": "fit-longest",
        "image_input_width": target_width, "image_input_height": target_height,
    })
    engine.infer(np.full((height, width, 3), 150, dtype=np.uint8))
    actual = runner.get_features_from_image.call_args.args[0]
    expected = np.zeros((target_height, target_width, 3), dtype=np.uint8)
    top = (target_height - content_height) // 2
    left = (target_width - content_width) // 2
    expected[top:top + content_height, left:left + content_width] = 150
    np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize("mode", [None, "fit-shortest", "squash"])
def test_other_resize_modes_keep_original_sdk_input(engine_factory, mode):
    engine, runner, _ = engine_factory({"image_resize_mode": mode})
    image = object()
    assert engine.infer(image) == [ModelDetection("milo", 0.952), ModelDetection("pepsi", 0.91)]
    runner.get_features_from_image.assert_called_once_with(image)
