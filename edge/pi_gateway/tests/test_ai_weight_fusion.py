"""Safety regression checks for the retired frame/weight shortcut."""

from __future__ import annotations

from vision_runner import AiObservationStore, VisionCandidateStore, VisionRunner


def test_raw_detection_does_not_publish_fusion_candidate_without_tracker() -> None:
    observations = AiObservationStore()
    candidates = VisionCandidateStore()
    runner = VisionRunner(
        model_path="unused.eim",
        camera_device=0,
        confidence_threshold=0.80,
        stable_frames=2,
        store=observations,
        candidate_store=candidates,
    )
    result = {
        "result": {
            "bounding_boxes": [
                {
                    "label": "pepsi_can_330ml",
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

    assert observations.latest(5.0) is not None
    assert candidates.drain() == []


def test_all_five_model_labels_map_to_canonical_skus() -> None:
    from product_catalog import load_default_catalog

    catalog = load_default_catalog()
    expected = {
        "th_milk": "th_true_milk_110ml",
        "milo": "milo_180ml",
        "pepsi": "pepsi_can_330ml",
        "pocky": "pocky_strawberry_38g",
        "nabati": "nabati_cheese_50g",
    }
    assert {
        product.ai_class: product.sku for product in catalog.all_products()
    } == expected
    for ai_class, sku in expected.items():
        assert catalog.resolve_product(ai_class).sku == sku
        assert catalog.resolve_product(ai_class.upper()).sku == sku
        assert catalog.resolve_product(sku).sku == sku

    assert catalog.resolve_product("unknown_product") is None
