import threading
import time

import pytest

from gateway.models import SessionContext
from gateway.session_controller import SessionController
from gateway.vision import Detection, VisionService, diff_counts

from tests.conftest import FakeBackend, FakeBridge, make_settings


class FakeCamera:
    def __init__(self) -> None:
        self.frame_index = 0
        self.started = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        pass

    def next_frame(self) -> None:
        self.frame_index += 1

    def read_latest(self):
        if self.frame_index == 0:
            return None
        return (f"frame-{self.frame_index}", time.monotonic(), self.frame_index)


class ScriptedModel:
    """Returns the next scripted list of (label, score) per classified frame."""

    labels = ["milo", "nabati", "pepsi", "pocky", "th_milk"]

    def __init__(self, script=None, delay=0.0) -> None:
        self.script = list(script or [])
        self.delay = delay
        self.frames_seen: list[str] = []

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def classify(self, frame):
        self.frames_seen.append(frame)
        if self.delay:
            time.sleep(self.delay)
        boxes = self.script.pop(0) if self.script else []
        return [Detection(label, score, 0, 0, 10, 10) for label, score in boxes], {
            "preprocess": 1.0,
            "dsp": 2.0,
            "inference": 3.0,
        }


def test_process_once_skips_already_seen_frames():
    camera, model = FakeCamera(), ScriptedModel()
    service = VisionService(model, camera)
    assert service.process_once() == -1  # no frame yet

    camera.next_frame()
    index = service.process_once()
    assert service.process_once(index) == index
    assert model.frames_seen == ["frame-1"]

    camera.next_frame()
    camera.next_frame()  # frame 2 is never classified: only the newest frame matters
    service.process_once(index)
    assert model.frames_seen == ["frame-1", "frame-3"]


def test_low_scores_are_dropped_and_counts_smoothed():
    camera = FakeCamera()
    model = ScriptedModel(
        [
            [("pepsi", 0.9), ("pepsi", 0.8), ("milo", 0.3)],
            [("pepsi", 0.9)],  # one missed pepsi box
            [("pepsi", 0.9), ("pepsi", 0.85)],
        ]
    )
    service = VisionService(model, camera, min_score=0.5, smoothing_frames=3)
    last = -1
    for _ in range(3):
        camera.next_frame()
        last = service.process_once(last)

    result = service.latest()
    assert result.counts == {"pepsi": 2}  # median of [2, 1, 2]
    assert all(d.label == "pepsi" for d in result.detections)
    assert set(result.timing_ms) == {"frame_age", "preprocess", "dsp", "inference", "total"}


def test_stats_report_percentiles_and_fps():
    camera = FakeCamera()
    service = VisionService(ScriptedModel(delay=0.01), camera)
    last = -1
    for _ in range(5):
        camera.next_frame()
        last = service.process_once(last)
    stats = service.stats()
    assert stats["frames"] == 5
    assert stats["inference_p50_ms"] == 3.0
    assert stats["total_p50_ms"] >= 10.0
    assert 20 < stats["fps"] <= 100  # ~10 ms per frame


def test_worker_only_runs_while_active_and_respects_max_fps():
    camera = FakeCamera()
    model = ScriptedModel()
    service = VisionService(model, camera, max_fps=20.0)
    service.start()
    try:
        camera.next_frame()
        time.sleep(0.1)
        assert model.frames_seen == []  # idle: no inference

        service.set_active(True)
        stop = threading.Event()

        def feed():
            while not stop.is_set():
                camera.next_frame()
                time.sleep(0.002)

        feeder = threading.Thread(target=feed, daemon=True)
        feeder.start()
        time.sleep(0.5)
        service.set_active(False)
        time.sleep(0.1)
        classified = len(model.frames_seen)
        time.sleep(0.2)
        stop.set()
        # ~20 fps cap over 0.5 s, even though the camera produced ~250 frames
        assert 5 <= classified <= 14
        assert len(model.frames_seen) == classified  # nothing after deactivation
    finally:
        service.stop()


def test_diff_counts():
    assert diff_counts({"pepsi": 3, "milo": 1}, {"pepsi": 2, "pocky": 1}) == {"milo": 1, "pepsi": 1, "pocky": -1}
    assert diff_counts({"pepsi": 1}, {"pepsi": 1}) == {}


class StubVision:
    def __init__(self) -> None:
        self.active_calls: list[bool] = []
        self.counts: dict[str, int] | None = None

    def set_active(self, active: bool) -> None:
        self.active_calls.append(active)

    @property
    def is_active(self) -> bool:
        return bool(self.active_calls and self.active_calls[-1])

    def latest(self):
        if self.counts is None:
            return None
        return type("Result", (), {"counts": self.counts})()


@pytest.fixture
def vision_rig(catalog):
    bridge, backend, vision = FakeBridge(), FakeBackend(), StubVision()
    backend.session_response = SessionContext("s-1", "SES-1", "cab-1", "CAB-TEST", "tok", "authorized")
    controller = SessionController(
        settings=make_settings(vision_linger_seconds=0.0),
        bridge=bridge,
        backend=backend,
        catalog=catalog,
        vision=vision,
    )
    return controller, bridge, backend, vision


def pump(controller, bridge, *lines):
    bridge.lines.extend(lines)
    controller.poll_once()


def test_vision_runs_from_session_start_until_door_closes(vision_rig):
    controller, bridge, backend, vision = vision_rig
    pump(controller, bridge, "WEIGHT:1000", "WEIGHT:1000", "WEIGHT:1000")
    assert vision.active_calls == []

    controller.start_session_from_qr("tok")
    assert vision.active_calls == [True]

    vision.counts = {"pepsi": 3, "milo": 1}
    pump(controller, bridge, "DOOR:open", "WEIGHT:650", "WEIGHT:650", "WEIGHT:650")
    vision.counts = {"pepsi": 2, "milo": 1}
    pump(controller, bridge, "DOOR:closed")
    controller.poll_once()

    assert vision.active_calls[-1] is False
    note = backend.finalize_calls[0]["payload"]["note"]
    assert note == "uncertain_events=0;vision_removed=pepsi:1"


def test_note_is_unchanged_without_vision(catalog):
    bridge, backend = FakeBridge(), FakeBackend()
    backend.session_response = SessionContext("s-1", "SES-1", "cab-1", "CAB-TEST", "tok", "authorized")
    controller = SessionController(settings=make_settings(), bridge=bridge, backend=backend, catalog=catalog)
    pump(controller, bridge, "WEIGHT:1000", "WEIGHT:1000", "WEIGHT:1000")
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "DOOR:open", "WEIGHT:650", "WEIGHT:650", "WEIGHT:650", "DOOR:closed")
    controller.poll_once()
    assert backend.finalize_calls[0]["payload"]["note"] == "uncertain_events=0"
