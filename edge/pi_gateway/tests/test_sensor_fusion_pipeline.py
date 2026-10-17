from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import (
    EventAction,
    FusionStatus,
    PlacementStatus,
    VisionCandidate,
    WeightEvent,
    WeightReading,
)
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_catalog as load_default_catalog
from product_motion_tracker import (
    MotionDetection,
    MotionTrackerConfig,
    ProductMotionTracker,
)
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from edge.pi_gateway.tests.legacy_shelf_layout import legacy_shelf_configuration as load_default_shelf_configuration
from temp_cart import TempCartReducer
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


def fusion() -> SensorFusionEngine:
    return SensorFusionEngine(
        catalog=load_default_catalog(),
        shelves=load_default_shelf_configuration(),
        config=SensorFusionConfig(fusion_time_window_ms=2500, min_vision_confidence=0.75),
    )


def vision(
    *,
    action: EventAction,
    sku: str | None,
    shelf: str,
    confidence: float = 0.93,
    label_scores: dict[str, float] | None = None,
    timestamp: float = 10.0,
) -> VisionCandidate:
    return VisionCandidate(
        candidate_id=f"vision-{action.value}-{sku}-{shelf}-{timestamp}",
        action=action,
        track_id=27,
        sku_id=sku,
        stable_label_confidence=confidence,
        source_shelf=shelf if action == EventAction.PICKUP else None,
        destination_shelf=shelf if action == EventAction.RETURN else None,
        trajectory=(
            (shelf, "transition", "gate", "outside")
            if action == EventAction.PICKUP
            else ("outside", "gate", "transition", shelf)
        ),
        timestamp_monotonic=timestamp,
        frame_seq=100,
        label_scores=label_scores or ({sku: confidence} if sku else {}),
    )


def weight(*, shelf: str, delta: float, timestamp: float = 10.7) -> WeightEvent:
    before = 1450.0 if shelf == "shelf_2" else 639.0
    return WeightEvent(
        event_id=f"weight-{shelf}-{delta}-{timestamp}",
        shelf_id=shelf,
        before_weight_g=before,
        after_weight_g=before + delta,
        delta_weight_g=delta,
        timestamp_monotonic=timestamp,
        sample_count=5,
    )


def test_normal_pepsi_pickup_confirms_and_adds_to_cart() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="pepsi", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-346.0),
    )
    cart = TempCartReducer(load_default_catalog()).rebuild([result])

    assert result.status == FusionStatus.CONFIRMED
    assert result.action == EventAction.PICKUP
    assert result.sku_id == "pepsi_can_330ml"
    assert cart.quantity_of("pepsi_can_330ml") == 1


def test_normal_pepsi_return_confirms_and_removes_from_cart() -> None:
    reducer = TempCartReducer(load_default_catalog())
    pickup = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="pepsi_can_330ml", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-345.0),
    )
    returned = fusion().fuse(
        vision(action=EventAction.RETURN, sku="pepsi_can_330ml", shelf="shelf_2", timestamp=20.0),
        weight(shelf="shelf_2", delta=344.0, timestamp=20.6),
    )
    cart = reducer.rebuild([pickup, returned])

    assert returned.status == FusionStatus.CONFIRMED
    assert returned.placement_status == PlacementStatus.CORRECT
    assert cart.quantity_of("pepsi_can_330ml") == 0


def test_wrong_shelf_return_removes_commerce_item_but_records_physical_error() -> None:
    reducer = TempCartReducer(load_default_catalog())
    pickup = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="pepsi_can_330ml", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-345.0),
    )
    returned = fusion().fuse(
        vision(action=EventAction.RETURN, sku="pepsi_can_330ml", shelf="shelf_1", timestamp=20.0),
        weight(shelf="shelf_1", delta=345.0, timestamp=20.5),
    )
    cart = reducer.rebuild([pickup, returned])

    assert returned.status == FusionStatus.CONFIRMED
    assert returned.placement_status == PlacementStatus.WRONG_SHELF
    assert returned.destination_shelf == "shelf_1"
    assert returned.expected_shelf == "shelf_2"
    assert cart.quantity_of("pepsi_can_330ml") == 0


def test_pocky_pickup_uses_vision_identity_with_compatible_weight() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="pocky_strawberry_38g", shelf="shelf_1"),
        weight(shelf="shelf_1", delta=-50.0),
    )
    assert result.status == FusionStatus.CONFIRMED
    assert result.sku_id == "pocky_strawberry_38g"


@pytest.mark.parametrize("action", [EventAction.PICKUP, EventAction.RETURN])
@pytest.mark.parametrize("mass,expected_status", [
    (48, FusionStatus.UNRESOLVED),
    (49, FusionStatus.CONFIRMED),
    (54, FusionStatus.CONFIRMED),
    (59, FusionStatus.CONFIRMED),
    (60, FusionStatus.UNRESOLVED),
])
def test_pocky_calibration_requires_54_plus_or_minus_5_grams(action, mass, expected_status):
    engine = fusion()
    product = engine.catalog.get_by_sku("pocky_strawberry_38g")
    assert product.unit_weight_grams == 54
    assert product.tolerance_grams == 5
    delta = -mass if action == EventAction.PICKUP else mass
    result = engine.fuse(
        vision(action=action, sku="pocky", shelf="shelf_1"),
        weight(shelf="shelf_1", delta=delta),
    )
    assert result.status == expected_status
    if expected_status == FusionStatus.UNRESOLVED:
        assert result.evidence["reason"] == "weight_not_compatible_with_vision_sku"
    else:
        assert result.sku_id == "pocky_strawberry_38g"


def test_edge_impulse_labels_resolve_to_canonical_skus() -> None:
    cases = (
        ("milo", "milo_180ml", "shelf_2", -190.0),
        ("pepsi", "pepsi_can_330ml", "shelf_2", -345.0),
        ("th_milk", "th_true_milk_110ml", "shelf_1", -113.0),
        ("pocky", "pocky_strawberry_38g", "shelf_1", -54.0),
        ("nabati", "nabati_cheese_50g", "shelf_1", -52.0),
    )

    for ai_class, expected_sku, shelf, delta in cases:
        result = fusion().fuse(
            vision(action=EventAction.PICKUP, sku=ai_class, shelf=shelf),
            weight(shelf=shelf, delta=delta),
        )

        assert result.status == FusionStatus.CONFIRMED
        assert result.sku_id == expected_sku


def test_direct_canonical_sku_still_resolves() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="milo_180ml", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-190.0),
    )

    assert result.status == FusionStatus.CONFIRMED
    assert result.sku_id == "milo_180ml"


def test_unknown_ai_label_is_unresolved_and_cart_unchanged() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="unknown", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-190.0),
    )
    cart = TempCartReducer(load_default_catalog()).rebuild([result])

    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence["reason"] == "vision_label_not_in_catalog"
    assert cart.total_quantity == 0


def test_ai_label_with_incompatible_weight_does_not_infer_another_sku() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="milo", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-345.0),
    )

    assert result.status == FusionStatus.UNRESOLVED
    assert result.sku_id == "milo_180ml"
    assert result.evidence["reason"] == "weight_not_compatible_with_vision_sku"


def test_ai_label_pickup_from_wrong_shelf_is_unresolved() -> None:
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="milo", shelf="shelf_1"),
        weight(shelf="shelf_1", delta=-190.0),
    )

    assert result.status == FusionStatus.UNRESOLVED
    assert result.sku_id == "milo_180ml"
    assert result.evidence["reason"] == "pickup_source_conflicts_catalog"


def test_ambiguous_pocky_nabati_is_unresolved_and_cart_unchanged() -> None:
    result = fusion().fuse(
        vision(
            action=EventAction.PICKUP,
            sku=None,
            shelf="shelf_1",
            confidence=0.52,
            label_scores={"pocky_strawberry_38g": 0.52, "nabati_cheese_50g": 0.48},
        ),
        weight(shelf="shelf_1", delta=-50.0),
    )
    reducer = TempCartReducer(load_default_catalog())
    cart = reducer.rebuild([result])

    assert result.status == FusionStatus.UNRESOLVED
    assert cart.total_quantity == 0


def tracker() -> ProductMotionTracker:
    return ProductMotionTracker(
        MotionTrackerConfig(
            shelf_rois={"shelf_2": ((0, 0), (1, 0), (1, 0.3), (0, 0.3))},
            transition_roi=((0, 0.3), (1, 0.3), (1, 0.55), (0, 0.55)),
            gate_roi=((0, 0.55), (1, 0.55), (1, 0.8), (0, 0.8)),
            max_missed_seconds=0.2,
            min_track_observations=2,
        )
    )


def detection(y: int, *, seq: int, timestamp: float) -> MotionDetection:
    return MotionDetection(
        label="pepsi_can_330ml",
        confidence=0.92,
        bbox={"x": 45, "y": y, "width": 10, "height": 10},
        frame_seq=seq,
        timestamp_monotonic=timestamp,
    )


def test_false_disappearance_without_gate_crossing_emits_no_pickup() -> None:
    motion = tracker()
    assert motion.update([detection(10, seq=1, timestamp=1.0)], frame_width=100, frame_height=100, observed_at_monotonic=1.0, frame_seq=1) == []
    assert motion.update([detection(20, seq=2, timestamp=1.1)], frame_width=100, frame_height=100, observed_at_monotonic=1.1, frame_seq=2) == []
    assert motion.update([], frame_width=100, frame_height=100, observed_at_monotonic=1.5, frame_seq=3) == []


def test_weight_noise_emits_no_event() -> None:
    detector = WeightEventDetector(
        WeightEventDetectorConfig(
            stable_window_size=5,
            stable_max_spread_g=6,
            settling_time_ms=0,
            minimum_delta_g=20,
            cooldown_ms=0,
        )
    )
    detector.reset({"shelf_1": 639.0})
    events = [
        detector.process(WeightReading("shelf_1", value, index * 0.1))
        for index, value in enumerate([639, 638, 640, 637, 639])
    ]
    assert all(event is None for event in events)


def test_backend_offline_keeps_confirmed_event_and_recovers_queue(tmp_path) -> None:
    ledger = EventLedger(tmp_path / "ledger.db")
    reducer = TempCartReducer(load_default_catalog())
    online = False
    queued: list[str] = []

    def sender(_session_id, result):
        if not online:
            return False
        queued.append(result.event_id)
        return True

    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=reducer, on_confirmed=sender
    )
    processor.start_session("session-1")
    processor.handle_vision(
        vision(action=EventAction.PICKUP, sku="pepsi_can_330ml", shelf="shelf_2")
    )
    processor.handle_weight(weight(shelf="shelf_2", delta=-345.0))

    assert processor.cart.quantity_of("pepsi_can_330ml") == 1
    assert len(ledger.list_pending_confirmed_for_session("session-1")) == 1

    online = True
    restarted = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=reducer, on_confirmed=sender
    )
    recovered = restarted.start_session("session-1")
    assert recovered.quantity_of("pepsi_can_330ml") == 1
    assert len(queued) == 1
    assert ledger.list_pending_confirmed_for_session("session-1") == []


def test_restart_rebuilds_cart_from_confirmed_ledger_events(tmp_path) -> None:
    ledger = EventLedger(tmp_path / "ledger.db")
    result = fusion().fuse(
        vision(action=EventAction.PICKUP, sku="milo_180ml", shelf="shelf_2"),
        weight(shelf="shelf_2", delta=-190.0),
    )
    assert ledger.append("session-restart", result)

    processor = EdgeEventProcessor(
        fusion=fusion(), ledger=ledger, reducer=TempCartReducer(load_default_catalog())
    )
    cart = processor.start_session("session-restart")
    assert cart.quantity_of("milo_180ml") == 1
