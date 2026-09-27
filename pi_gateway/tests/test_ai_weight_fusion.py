from __future__ import annotations

import os
import sys
import time

import pytest


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_weight_fusion import AiWeightFusion
from models import AiObservation, WeightDetection
from product_catalog import load_default_catalog
from temp_cart import TempCart
from vision_runner import AiObservationStore, VisionRunner


def weight_detection(direction: str, delta_g: float) -> WeightDetection:
    return WeightDetection(
        direction=direction,
        confidence="uncertain",
        delta_g=delta_g,
        matched_weight_g=None,
        residual_g=None,
        reason="weight_only",
    )


def observation(label: str, *, age_seconds: float = 0.0) -> AiObservation:
    return AiObservation(
        label=label,
        confidence=0.94,
        observed_at_monotonic=time.monotonic() - age_seconds,
        consecutive_frames=3,
        bounding_box={"x": 10, "y": 20, "width": 80, "height": 100},
    )


def motion_observation(
    label: str,
    direction: str,
    *,
    track_id: int = 1,
) -> AiObservation:
    return AiObservation(
        label=label,
        confidence=0.94,
        observed_at_monotonic=time.monotonic(),
        consecutive_frames=1,
        bounding_box={"x": 10, "y": 20, "width": 80, "height": 100},
        motion_direction=direction,
        motion_event_id=f"track-{track_id}:{direction}",
        track_id=track_id,
    )


def build_fusion(store: AiObservationStore) -> AiWeightFusion:
    return AiWeightFusion(
        catalog=load_default_catalog(),
        observations=store,
        observation_ttl_seconds=5.0,
        max_match_quantity=1,
    )


def test_fusion_uses_ai_label_to_disambiguate_similar_box_weights():
    store = AiObservationStore()
    store.update(observation("vinamilk_chocolate"))

    result = build_fusion(store).fuse(weight_detection("pickup", -188.0), TempCart())

    assert result.confidence == "high"
    assert result.reason == "ai_weight_fusion"
    assert result.sku == "vinamilk_chocolate"
    assert result.quantity == 1
    assert result.residual_g == 0.0
    assert store.latest(5.0) is None


def test_fusion_accepts_weight_delta_within_catalog_tolerance():
    store = AiObservationStore()
    store.update(observation("ovaltine"))

    cart = TempCart()
    fusion = build_fusion(store)
    result = fusion.fuse(weight_detection("pickup", -175.0), cart)

    assert result.confidence == "high"
    assert result.reason == "ai_weight_fusion"
    assert result.sku == "ovaltine"
    assert result.residual_g == 8.0

    cart.add_item(load_default_catalog().get_by_sku("ovaltine"), 1)
    store.update(observation("ovaltine"))
    put_back = fusion.fuse(weight_detection("put_back", 190.0), cart)

    assert put_back.confidence == "high"
    assert put_back.reason == "ai_weight_fusion"
    assert put_back.sku == "ovaltine"
    assert put_back.residual_g == 7.0


def test_fusion_rejects_ai_and_weight_mismatch():
    store = AiObservationStore()
    store.update(observation("milo"))

    result = build_fusion(store).fuse(weight_detection("pickup", -188.0), TempCart())

    assert result.confidence == "uncertain"
    assert result.reason == "ai_weight_mismatch"
    assert result.sku is None


def test_fusion_uses_recent_weight_compatible_label_when_latest_frame_is_wrong():
    store = AiObservationStore()
    for _ in range(8):
        store.update(observation("vinamilk_chocolate"))
    for _ in range(4):
        store.update(observation("th_milk"))

    result = build_fusion(store).fuse(weight_detection("pickup", -188.0), TempCart())

    assert result.confidence == "high"
    assert result.reason == "ai_weight_fusion"
    assert result.sku == "vinamilk_chocolate"
    assert result.residual_g == 0.0
    assert store.latest(5.0) is None


def test_fusion_rejects_stale_ai_observation():
    store = AiObservationStore()
    store.update(observation("vinamilk_less_sugar", age_seconds=6.0))

    result = build_fusion(store).fuse(weight_detection("pickup", -187.0), TempCart())

    assert result.confidence == "uncertain"
    assert result.reason == "ai_observation_missing_or_stale"


def test_fusion_does_not_use_pickup_motion_as_return_evidence():
    store = AiObservationStore()
    store.update(motion_observation("ovaltine", "pickup"))

    result = build_fusion(store).fuse(
        weight_detection("put_back", 183.0),
        TempCart(),
    )

    assert result.confidence == "uncertain"
    assert result.reason == "ai_observation_missing_or_stale"


def test_tracking_requires_two_crossing_events_before_accepting_quantity_two():
    store = AiObservationStore()
    store.update(motion_observation("vinamilk_chocolate", "pickup", track_id=1))
    fusion = AiWeightFusion(
        catalog=load_default_catalog(),
        observations=store,
        observation_ttl_seconds=5.0,
        max_match_quantity=2,
    )

    merged_box_result = fusion.fuse(
        weight_detection("pickup", -376.0),
        TempCart(),
    )
    assert merged_box_result.confidence == "uncertain"

    store.update(motion_observation("vinamilk_chocolate", "pickup", track_id=2))
    two_track_result = fusion.fuse(
        weight_detection("pickup", -376.0),
        TempCart(),
    )
    assert two_track_result.confidence == "high"
    assert two_track_result.sku == "vinamilk_chocolate"
    assert two_track_result.quantity == 2


def test_fusion_maps_new_model_label_directly_to_business_sku():
    store = AiObservationStore()
    store.update(observation("vinamilk_less_sugar"))

    result = build_fusion(store).fuse(weight_detection("pickup", -187.0), TempCart())

    assert result.sku == "vinamilk_less_sugar"
    assert result.reason == "ai_weight_fusion"


@pytest.mark.parametrize(
    ("sku", "ai_label"),
    [
        ("milo", "milo"),
        ("th_milk", "th_milk"),
        ("ovaltine", "ovaltine"),
        ("vinamilk_chocolate", "vinamilk_chocolate"),
        ("vinamilk_less_sugar", "vinamilk_less_sugar"),
    ],
)
def test_every_catalog_product_supports_pickup_and_put_back(sku, ai_label):
    catalog = load_default_catalog()
    product = catalog.get_by_sku(sku)
    assert product is not None

    store = AiObservationStore()
    fusion = build_fusion(store)
    cart = TempCart()

    for _ in range(3):
        store.update(observation(ai_label))
    pickup = fusion.fuse(
        weight_detection("pickup", -product.unit_weight_grams),
        cart,
    )
    assert pickup.confidence == "high"
    assert pickup.sku == sku
    assert pickup.quantity == 1
    cart.add_item(product)

    for _ in range(3):
        store.update(observation(ai_label))
    put_back = fusion.fuse(
        weight_detection("put_back", product.unit_weight_grams),
        cart,
    )
    assert put_back.confidence == "high"
    assert put_back.sku == sku
    assert put_back.quantity == 1


def test_put_back_uses_unique_cart_weight_when_fresh_ai_frame_is_missing():
    catalog = load_default_catalog()
    ovaltine = catalog.get_by_sku("ovaltine")
    assert ovaltine is not None
    cart = TempCart()
    cart.add_item(ovaltine)

    result = build_fusion(AiObservationStore()).fuse(
        weight_detection("put_back", 183.0),
        cart,
    )

    assert result.confidence == "high"
    assert result.reason == "cart_weight_put_back"
    assert result.sku == "ovaltine"
    assert result.residual_g == 0.0


def test_put_back_without_ai_stays_uncertain_for_similar_cart_products():
    catalog = load_default_catalog()
    ovaltine = catalog.get_by_sku("ovaltine")
    vinamilk_less_sugar = catalog.get_by_sku("vinamilk_less_sugar")
    assert ovaltine is not None
    assert vinamilk_less_sugar is not None
    cart = TempCart()
    cart.add_item(ovaltine)
    cart.add_item(vinamilk_less_sugar)

    result = build_fusion(AiObservationStore()).fuse(
        weight_detection("put_back", 185.0),
        cart,
    )

    assert result.confidence == "uncertain"
    assert result.reason == "ai_observation_missing_or_stale"


def test_vision_requires_consecutive_high_confidence_frames():
    store = AiObservationStore()
    runner = VisionRunner(
        model_path="unused-in-unit-test.eim",
        camera_device=0,
        confidence_threshold=0.80,
        stable_frames=3,
        store=store,
    )
    result = {
        "result": {
            "bounding_boxes": [
                {
                    "label": "vinamilk_chocolate",
                    "value": 0.94,
                    "x": 10,
                    "y": 20,
                    "width": 80,
                    "height": 100,
                }
            ]
        }
    }

    runner._handle_result(result)
    runner._handle_result(result)
    assert store.latest(5.0) is None

    runner._handle_result(result)
    latest = store.latest(5.0)
    assert latest is not None
    assert latest.label == "vinamilk_chocolate"
    assert latest.consecutive_frames == 3
