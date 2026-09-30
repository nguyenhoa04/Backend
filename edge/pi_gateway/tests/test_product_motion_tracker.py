from __future__ import annotations

from dataclasses import replace

from product_motion_tracker import MotionDetection, MotionTrackerConfig, ProductMotionTracker


FRAME = 1000


def config() -> MotionTrackerConfig:
    return MotionTrackerConfig(
        shelf_rois={
            "shelf_1": ((0.05, 0.05), (0.95, 0.05), (0.95, 0.30), (0.05, 0.30)),
            "shelf_2": ((0.05, 0.30), (0.95, 0.30), (0.95, 0.55), (0.05, 0.55)),
        },
        transition_roi=((0.05, 0.55), (0.95, 0.55), (0.95, 0.70), (0.05, 0.70)),
        gate_roi=((0.05, 0.70), (0.95, 0.70), (0.95, 0.88), (0.05, 0.88)),
        max_match_distance=0.30,
        min_track_observations=3,
        min_label_average_confidence=0.75,
        min_label_margin=0.12,
    )


def detection(label: str, y: float, *, confidence: float = 0.92) -> MotionDetection:
    return MotionDetection(
        label=label,
        confidence=confidence,
        bbox={"x": 450, "y": int(y * FRAME), "width": 100, "height": 80},
    )


def update(tracker, detections, timestamp):
    return tracker.update(
        detections,
        frame_width=FRAME,
        frame_height=FRAME,
        observed_at_monotonic=timestamp,
        frame_seq=int(timestamp * 10) + 1,
    )


def test_valid_shelf_transition_gate_outside_emits_one_pickup() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    for timestamp, y in [(0.0, 0.36), (0.1, 0.58), (0.2, 0.73), (0.3, 0.92)]:
        events += update(tracker, [detection("pepsi_can_330ml", y)], timestamp)
    assert len(events) == 1
    assert events[0].direction == "pickup"
    assert events[0].source_shelf == "shelf_2"
    assert events[0].label == "pepsi_can_330ml"


def test_valid_outside_gate_transition_shelf_emits_return() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    for timestamp, y in [(0.0, 0.92), (0.1, 0.73), (0.2, 0.58), (0.3, 0.36)]:
        events += update(tracker, [detection("pepsi_can_330ml", y)], timestamp)
    assert len(events) == 1
    assert events[0].direction == "put_back"
    assert events[0].destination_shelf == "shelf_2"


def test_confidence_weighted_voting_ignores_one_wrong_frame() -> None:
    tracker = ProductMotionTracker(config())
    events = []
    samples = [
        (0.0, 0.36, "milo_180ml", 0.82),
        (0.1, 0.58, "milo_180ml", 0.91),
        (0.2, 0.73, "th_true_milk_110ml", 0.51),
        (0.3, 0.92, "milo_180ml", 0.89),
    ]
    for timestamp, y, label, confidence in samples:
        events += update(tracker, [detection(label, y, confidence=confidence)], timestamp)
    assert len(events) == 1
    assert events[0].label == "milo_180ml"


def test_expiry_alone_never_emits_action() -> None:
    tracker = ProductMotionTracker(config())
    update(tracker, [detection("pepsi_can_330ml", 0.36)], 0.0)
    update(tracker, [detection("pepsi_can_330ml", 0.40)], 0.1)
    assert update(tracker, [], 2.0) == []


def test_product_zone_is_additional_configured_evidence() -> None:
    tracker_config = replace(
        config(),
        product_zones={
            "zone_e": (
                "shelf_2",
                "pepsi_can_330ml",
                ((0.4, 0.30), (0.7, 0.30), (0.7, 0.55), (0.4, 0.55)),
            )
        },
    )
    tracker = ProductMotionTracker(tracker_config)
    events = []
    for timestamp, y in [(0.0, 0.36), (0.1, 0.58), (0.2, 0.73), (0.3, 0.92)]:
        events += update(tracker, [detection("pepsi_can_330ml", y)], timestamp)

    assert events[0].source_product_zone == "zone_e"
    assert events[0].product_zone_expected_sku == "pepsi_can_330ml"
