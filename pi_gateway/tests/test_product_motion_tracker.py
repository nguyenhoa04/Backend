from __future__ import annotations

from product_motion_tracker import (
    MotionDetection,
    MotionTrackerConfig,
    ProductMotionTracker,
)
from vision_runner import AiObservationStore, VisionRunner


FRAME = 1000


def config(**overrides) -> MotionTrackerConfig:
    values = {
        "visible_roi": ((0.05, 0.20), (0.95, 0.20), (0.95, 0.75), (0.05, 0.75)),
        "gate_roi": ((0.05, 0.70), (0.95, 0.70), (0.95, 0.95), (0.05, 0.95)),
        "pickup_min_vertical_travel": 0.08,
        "return_min_vertical_travel": 0.08,
        "max_match_distance": 0.24,
        "max_missed_seconds": 0.50,
        "min_track_observations": 3,
        "min_label_average_confidence": 0.75,
        "min_label_margin": 0.12,
        "return_gate_progress": 0.50,
    }
    values.update(overrides)
    return MotionTrackerConfig(**values)


def detection(label: str, x: float, y: float, confidence: float = 0.92):
    width = 0.10
    height = 0.12
    return MotionDetection(
        label=label,
        confidence=confidence,
        bbox={
            "x": int((x - width / 2) * FRAME),
            "y": int((y - height / 2) * FRAME),
            "width": int(width * FRAME),
            "height": int(height * FRAME),
        },
    )


def update(tracker, detections, timestamp):
    return tracker.update(
        detections,
        frame_width=FRAME,
        frame_height=FRAME,
        observed_at_monotonic=timestamp,
    )


def test_single_product_pickup_emits_exactly_once() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    events += update(tracker, [detection("ovaltine", 0.5, 0.86)], 0.0)
    events += update(tracker, [detection("ovaltine", 0.5, 0.76)], 0.1)
    events += update(tracker, [detection("ovaltine", 0.5, 0.64)], 0.2)
    events += update(tracker, [detection("ovaltine", 0.5, 0.52)], 0.3)
    events += update(tracker, [detection("ovaltine", 0.5, 0.40)], 0.4)

    assert [(event.direction, event.label) for event in events] == [
        ("pickup", "ovaltine")
    ]
    assert events[0].confirmed is True


def test_pickup_then_return_requires_downward_gate_disappearance() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    frames = [
        (0.0, 0.86),
        (0.1, 0.76),
        (0.2, 0.64),
        (0.3, 0.52),
        (0.4, 0.62),
        (0.5, 0.73),
        (0.6, 0.85),
    ]
    for timestamp, y in frames:
        events += update(tracker, [detection("ovaltine", 0.5, y)], timestamp)

    # Return is not confirmed while the box is still visible on the gate.
    assert [event.direction for event in events] == ["pickup"]
    events += update(tracker, [], 1.2)

    assert [event.direction for event in events] == ["pickup", "put_back"]
    assert events[-1].label == "ovaltine"
    assert events[-1].confirmed is True


def test_two_products_keep_separate_tracks_and_emit_two_pickups() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    for timestamp, y in [(0.0, 0.86), (0.1, 0.76), (0.2, 0.64), (0.3, 0.52)]:
        events += update(
            tracker,
            [
                detection("vinamilk_less_sugar", 0.35, y),
                detection("vinamilk_less_sugar", 0.65, y),
            ],
            timestamp,
        )

    pickups = [event for event in events if event.direction == "pickup"]
    assert len(pickups) == 2
    assert len({event.track_id for event in pickups}) == 2
    assert all(event.label == "vinamilk_less_sugar" for event in pickups)


def test_product_taken_out_of_frame_is_not_counted_twice_or_as_return() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    for timestamp, y in [(0.0, 0.86), (0.1, 0.76), (0.2, 0.64), (0.3, 0.50)]:
        events += update(tracker, [detection("milo", 0.5, y)], timestamp)
    events += update(tracker, [], 1.0)

    assert [(event.direction, event.label) for event in events] == [
        ("pickup", "milo")
    ]


def test_label_voting_tolerates_a_short_wrong_label_run() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    samples = [
        (0.0, "ovaltine", 0.86),
        (0.1, "vinamilk_less_sugar", 0.76),
        (0.2, "ovaltine", 0.64),
        (0.3, "ovaltine", 0.52),
    ]
    for timestamp, label, y in samples:
        events += update(tracker, [detection(label, 0.5, y)], timestamp)

    assert len(events) == 1
    assert events[0].label == "ovaltine"
    assert events[0].confirmed is True


def test_return_disappearing_away_from_gate_is_not_emitted() -> None:
    tracker = ProductMotionTracker(config())
    for timestamp, y in [(0.0, 0.50), (0.1, 0.46), (0.2, 0.42)]:
        assert update(tracker, [detection("th_milk", 0.5, y)], timestamp) == []

    assert update(tracker, [], 1.0) == []


def test_overlapping_duplicate_boxes_do_not_create_duplicate_tracks() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    for timestamp, y in [(0.0, 0.86), (0.1, 0.76), (0.2, 0.64), (0.3, 0.52)]:
        events += update(
            tracker,
            [
                detection("vinamilk_chocolate", 0.50, y, 0.93),
                detection("vinamilk_less_sugar", 0.505, y, 0.84),
            ],
            timestamp,
        )

    assert len(events) == 1
    assert events[0].label == "vinamilk_chocolate"


def test_vision_runner_publishes_only_crossing_event_to_fusion_store() -> None:
    store = AiObservationStore()
    runner = VisionRunner(
        model_path="unused.eim",
        camera_device=0,
        confidence_threshold=0.80,
        stable_frames=3,
        store=store,
        motion_tracker=ProductMotionTracker(config()),
        motion_shadow_mode=False,
    )

    for timestamp, y in [(0.0, 0.86), (0.1, 0.76), (0.2, 0.64), (0.3, 0.52)]:
        box = detection("ovaltine", 0.5, y)
        runner._handle_result(
            {
                "result": {
                    "bounding_boxes": [
                        {"label": box.label, "value": box.confidence, **box.bbox}
                    ]
                }
            },
            frame_size=(FRAME, FRAME),
            observed_at_monotonic=timestamp,
        )

    observation = store.latest(5.0)
    # Synthetic monotonic timestamps are old, so inspect the unexpired history
    # using a very large window.
    assert observation is None
    history = store.recent(10**12)
    assert len(history) == 1
    assert history[0].label == "ovaltine"
    assert history[0].motion_direction == "pickup"
    assert history[0].motion_event_id == "track-1:pickup"


def test_vision_runner_shadow_mode_never_exposes_motion_to_cart_fusion() -> None:
    store = AiObservationStore()
    runner = VisionRunner(
        model_path="unused.eim",
        camera_device=0,
        confidence_threshold=0.80,
        stable_frames=3,
        store=store,
        motion_tracker=ProductMotionTracker(config()),
        motion_shadow_mode=True,
    )

    for timestamp, y in [(0.0, 0.86), (0.1, 0.76), (0.2, 0.64), (0.3, 0.52)]:
        box = detection("ovaltine", 0.5, y)
        runner._handle_result(
            {
                "result": {
                    "bounding_boxes": [
                        {"label": box.label, "value": box.confidence, **box.bbox}
                    ]
                }
            },
            frame_size=(FRAME, FRAME),
            observed_at_monotonic=timestamp,
        )

    assert store.recent(10**12) == []
