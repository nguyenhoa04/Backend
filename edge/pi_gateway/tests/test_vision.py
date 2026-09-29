import threading
import time

from gateway.vision import Detection, VisionService, diff_counts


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


def test_box_to_frame_inverts_each_resize_mode():
    from gateway.vision import box_to_frame

    box = Detection("pepsi", 0.9, 100, 50, 40, 80)
    # 640x480 frame, 320x320 model. fit-shortest: centre 480x480 crop scaled by 1.5.
    assert box_to_frame(box, 640, 480, 320, 320, "fit-shortest") == (80 + 150, 75, 60, 120)
    # squash: x scaled by 2, y by 1.5.
    assert box_to_frame(box, 640, 480, 320, 320, "squash") == (200, 75, 80, 120)
    # fit-longest: 640x480 -> 320x240 letterboxed with 40 px top/bottom padding; scale 0.5.
    assert box_to_frame(box, 640, 480, 320, 320, "fit-longest") == (200, 20, 80, 160)
    # Boxes are clipped to the frame.
    assert box_to_frame(Detection("x", 1, 300, 300, 50, 50), 640, 480, 320, 320, "squash") == (600, 450, 40, 30)
