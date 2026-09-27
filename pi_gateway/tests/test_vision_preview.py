from __future__ import annotations

from vision_preview import VisionPreviewServer


def test_preview_exposes_best_box_even_below_acceptance_threshold() -> None:
    preview = VisionPreviewServer(
        host="127.0.0.1", port=8765, confidence_threshold=0.80
    )

    status = preview._status_from_result(
        {
            "result": {
                "bounding_boxes": [
                    {
                        "label": "vinamilk_chocolate",
                        "value": 0.73,
                        "x": 1,
                        "y": 2,
                        "width": 30,
                        "height": 40,
                    },
                    {
                        "label": "vinamilk_less_sugar",
                        "value": 0.22,
                        "x": 4,
                        "y": 5,
                        "width": 10,
                        "height": 20,
                    },
                ]
            }
        }
    )

    assert status["label"] == "vinamilk_chocolate"
    assert status["confidence"] == 0.73
    assert status["accepted"] is False
    assert [box["label"] for box in status["boxes"]] == [
        "vinamilk_chocolate",
        "vinamilk_less_sugar",
    ]


def test_preview_supports_classification_models() -> None:
    preview = VisionPreviewServer(
        host="127.0.0.1", port=8765, confidence_threshold=0.80
    )

    status = preview._status_from_result(
        {"result": {"classification": {"milo": 0.12, "ovaltine": 0.91}}}
    )

    assert status["label"] == "ovaltine"
    assert status["confidence"] == 0.91
    assert status["accepted"] is True
    assert status["boxes"] == []
