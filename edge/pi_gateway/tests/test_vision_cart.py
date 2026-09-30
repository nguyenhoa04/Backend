import pathlib
import time

import pytest

from gateway.models import SessionContext
from gateway.product_catalog import load_catalog
from gateway.session_controller import SessionController
from gateway.vision import VisionResult
from gateway.vision_cart import ReconcileStatus, VisionCartReconciler

from tests.conftest import FakeBackend, FakeBridge, make_settings


CATALOG_PATH = pathlib.Path(__file__).resolve().parents[1] / "products.drink_v2.json"


@pytest.fixture
def drinks():
    return load_catalog(str(CATALOG_PATH))


# --- Reconciler -------------------------------------------------------------


def test_taken_items_are_baseline_minus_current(drinks):
    reconciler = VisionCartReconciler(drinks)
    outcome = reconciler.reconcile({"pepsi": 3, "milo": 2}, {"pepsi": 1, "milo": 2}, removed_weight_g=690.0)
    assert outcome.status == ReconcileStatus.APPLIED
    assert outcome.quantities == {"PEPSI-330": 2}
    assert outcome.expected_removed_g == 690.0


def test_weight_mismatch_rejects_the_reading(drinks):
    reconciler = VisionCartReconciler(drinks, weight_slack_g=30.0)
    # Camera says 2 Pepsi (690 g) left, but the shelf only lost 345 g: one Pepsi is probably occluded.
    outcome = reconciler.reconcile({"pepsi": 3}, {"pepsi": 1}, removed_weight_g=345.0)
    assert outcome.status == ReconcileStatus.WEIGHT_MISMATCH
    assert outcome.allowed_error_g == 2 * 15.0 + 30.0


def test_weight_check_can_be_disabled(drinks):
    reconciler = VisionCartReconciler(drinks, weight_check=False)
    outcome = reconciler.reconcile({"pepsi": 3}, {"pepsi": 1}, removed_weight_g=345.0)
    assert outcome.applied and outcome.quantities == {"PEPSI-330": 2}


def test_empty_view_is_rejected_unless_weight_confirms(drinks):
    reconciler = VisionCartReconciler(drinks)
    dark = reconciler.reconcile({"pepsi": 2, "milo": 1}, {}, removed_weight_g=5.0)
    assert dark.status == ReconcileStatus.WEIGHT_MISMATCH  # weight says nothing left

    no_scale = reconciler.reconcile({"pepsi": 2}, {}, removed_weight_g=None)
    assert no_scale.status == ReconcileStatus.EMPTY_VIEW

    really_emptied = reconciler.reconcile({"pepsi": 2}, {}, removed_weight_g=690.0)
    assert really_emptied.applied and really_emptied.quantities == {"PEPSI-330": 2}


def test_unknown_and_appeared_labels_are_reported_not_billed(drinks):
    reconciler = VisionCartReconciler(drinks)
    outcome = reconciler.reconcile({"pepsi": 2, "sprite": 1}, {"pepsi": 1, "milo": 1}, removed_weight_g=100.0)
    assert outcome.applied
    assert outcome.quantities == {"PEPSI-330": 1}
    assert outcome.unknown_labels == {"sprite": 1}
    assert outcome.appeared == {"milo": 1}


def test_appeared_labels_do_not_skip_the_weight_check(drinks):
    reconciler = VisionCartReconciler(drinks)
    # The baseline missed a Milo behind a Pepsi. A Pepsi really left the shelf: bill it.
    ok = reconciler.reconcile({"pepsi": 3, "milo": 1}, {"pepsi": 2, "milo": 2}, removed_weight_g=345.0)
    assert ok.applied and ok.quantities == {"PEPSI-330": 1} and ok.appeared == {"milo": 1}

    # A Pepsi now looks like a Milo, but nothing left the shelf: do not bill the Pepsi.
    flipped = reconciler.reconcile({"pepsi": 3, "milo": 1}, {"pepsi": 2, "milo": 2}, removed_weight_g=2.0)
    assert flipped.status == ReconcileStatus.WEIGHT_MISMATCH


def test_products_without_weights_skip_the_check(drinks):
    from gateway.models import ProductCatalogItem
    from gateway.product_catalog import ProductCatalog

    catalog = ProductCatalog([ProductCatalogItem("P", "Pepsi", 12000, 0.0, 0.0, vision_label="pepsi")])
    outcome = VisionCartReconciler(catalog).reconcile({"pepsi": 2}, {"pepsi": 1}, removed_weight_g=999.0)
    assert outcome.applied and outcome.quantities == {"P": 1}


def test_catalog_file_rejects_duplicate_labels(tmp_path):
    path = tmp_path / "products.json"
    path.write_text(
        '[{"sku": "A", "name": "A", "unit_price": 1, "vision_label": "x"},'
        ' {"sku": "B", "name": "B", "unit_price": 1, "vision_label": "x"}]'
    )
    with pytest.raises(ValueError):
        load_catalog(str(path))


# --- Controller -------------------------------------------------------------


class ScriptedVision:
    """Stands in for VisionService: each show() is a new smoothed reading captured 'now'."""

    def __init__(self) -> None:
        self.active_calls: list[bool] = []
        self._result: VisionResult | None = None
        self._index = 0

    def set_active(self, active: bool) -> None:
        self.active_calls.append(active)

    @property
    def is_active(self) -> bool:
        return bool(self.active_calls and self.active_calls[-1])

    def latest(self) -> VisionResult | None:
        return self._result

    def show(self, counts: dict[str, int]) -> None:
        self._index += 1
        now = time.monotonic()
        self._result = VisionResult(self._index, now, (), dict(counts), {}, window_started_at=now)


def build(drinks, **settings):
    bridge, backend, vision = FakeBridge(), FakeBackend(), ScriptedVision()
    backend.session_response = SessionContext("s-1", "SES-1", "cab-1", "CAB-TEST", "tok", "authorized")
    defaults = {"vision_linger_seconds": 0.0, "vision_final_wait_seconds": 0.0}
    defaults.update(settings)
    controller = SessionController(
        settings=make_settings(**defaults), bridge=bridge, backend=backend, catalog=drinks, vision=vision
    )
    return controller, bridge, backend, vision


def weigh(controller, bridge, grams, samples=3):
    bridge.lines.extend([f"WEIGHT:{grams}"] * samples)
    controller.poll_once()


def see(controller, vision, counts):
    vision.show(counts)
    controller.poll_once()


def cart(controller) -> dict[str, int]:
    return {item.sku: item.quantity for item in controller._cart.items()}


def start_shopping(controller, bridge, vision, shelf):
    weigh(controller, bridge, 2000)
    controller.start_session_from_qr("tok")
    see(controller, vision, shelf)  # settled "before" view
    bridge.lines.append("DOOR:open")
    controller.poll_once()


def test_camera_builds_the_cart_and_weight_confirms(drinks):
    controller, bridge, backend, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3, "milo": 1})

    weigh(controller, bridge, 1655)  # one Pepsi (345 g) lifted out
    see(controller, vision, {"pepsi": 2, "milo": 1})
    assert cart(controller) == {"PEPSI-330": 1}

    weigh(controller, bridge, 1460)  # plus one Milo (195 g)
    see(controller, vision, {"pepsi": 2})
    assert cart(controller) == {"PEPSI-330": 1, "MILO-180": 1}

    weigh(controller, bridge, 1655)  # Milo put back
    see(controller, vision, {"pepsi": 2, "milo": 1})
    assert cart(controller) == {"PEPSI-330": 1}

    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    see(controller, vision, {"pepsi": 2, "milo": 1})  # final settled view after closing

    payload = backend.finalize_calls[0]["payload"]
    assert [(i["sku"], i["quantity"], i["unit_price"]) for i in payload["items"]] == [("PEPSI-330", 1, 12000)]
    assert payload["note"] == "uncertain_events=0;cart_source=vision;vision_taken=PEPSI-330:1;vision_rejections=0"
    assert controller.session is None


def test_readings_while_a_hand_is_in_the_cabinet_are_ignored(drinks):
    controller, bridge, _, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})

    # Hand on the shelf: weight is jumping, bottles are occluded.
    bridge.lines.extend(["WEIGHT:1900", "WEIGHT:1500", "WEIGHT:1700"])
    controller.poll_once()
    see(controller, vision, {"pepsi": 0})
    assert cart(controller) == {}

    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    assert cart(controller) == {"PEPSI-330": 1}


def test_reading_before_weight_settled_is_not_used_even_if_shown_after(drinks):
    controller, bridge, _, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    bridge.lines.extend(["WEIGHT:1900", "WEIGHT:1500"])
    controller.poll_once()
    vision.show({"pepsi": 1})  # captured while unstable...
    weigh(controller, bridge, 1655)  # ...and only processed after the shelf settled
    assert cart(controller) == {}


def test_weight_mismatch_keeps_last_good_cart(drinks):
    controller, bridge, _, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    assert cart(controller) == {"PEPSI-330": 1}

    see(controller, vision, {"pepsi": 1})  # a Pepsi hidden behind another; weight unchanged
    assert cart(controller) == {"PEPSI-330": 1}
    see(controller, vision, {"pepsi": 1})  # the same bad reading again is not double counted
    assert controller._cart.uncertain_events == 1
    assert controller._vision_cart.rejections == 1


def test_dark_frame_after_door_close_does_not_bill_the_whole_shelf(drinks):
    controller, bridge, backend, vision = build(drinks, vision_final_wait_seconds=5.0)
    start_shopping(controller, bridge, vision, {"pepsi": 3, "milo": 2})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2, "milo": 2})

    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    see(controller, vision, {})  # lights off inside the cabinet

    payload = backend.finalize_calls[0]["payload"]
    assert [(i["sku"], i["quantity"]) for i in payload["items"]] == [("PEPSI-330", 1)]
    assert "vision_rejections=1" in payload["note"]


def test_finalize_waits_for_a_final_reading_then_times_out(drinks):
    controller, bridge, backend, vision = build(drinks, vision_final_wait_seconds=0.2)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    assert backend.finalize_calls == []  # waiting for the camera

    time.sleep(0.25)
    controller.poll_once()
    assert len(backend.finalize_calls) == 1  # finalized with the last accepted cart


def test_baseline_waits_until_shelf_is_untouched(drinks):
    controller, bridge, _, vision = build(drinks)
    weigh(controller, bridge, 2000)
    controller.start_session_from_qr("tok")
    weigh(controller, bridge, 1655)  # something already lifted before the camera had a view
    see(controller, vision, {"pepsi": 2})
    assert controller._vision_cart.baseline_counts is None

    weigh(controller, bridge, 2000)  # put back; shelf is back to its session-start weight
    see(controller, vision, {"pepsi": 3})
    assert controller._vision_cart.baseline_counts == {"pepsi": 3}


def test_weight_events_do_not_change_the_cart_in_vision_mode(drinks):
    controller, bridge, _, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)  # weight engine sees a 345 g pickup
    assert cart(controller) == {}  # no camera reading yet, so nothing billed


def test_without_vision_the_weight_cart_is_unchanged(drinks):
    bridge, backend = FakeBridge(), FakeBackend()
    backend.session_response = SessionContext("s-1", "SES-1", "cab-1", "CAB-TEST", "tok", "authorized")
    controller = SessionController(settings=make_settings(), bridge=bridge, backend=backend, catalog=drinks)
    weigh(controller, bridge, 2000)
    controller.start_session_from_qr("tok")
    bridge.lines.append("DOOR:open")
    weigh(controller, bridge, 1655)
    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    controller.poll_once()
    payload = backend.finalize_calls[0]["payload"]
    assert [(i["sku"], i["quantity"]) for i in payload["items"]] == [("PEPSI-330", 1)]
    assert payload["note"] == "uncertain_events=0"


def test_snapshot_reports_cart_vision_state_and_frame_boxes(drinks):
    from gateway.vision import Detection

    controller, bridge, _, vision = build(drinks)
    vision.describe = lambda: {
        "labels": ["pepsi"], "input_width": 320, "input_height": 320, "resize_mode": "fit-shortest",
        "shared_memory": True, "camera_connected": True,
    }
    vision.stats = lambda: {"fps": 4.0}
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    vision._result = VisionResult(
        99, time.monotonic(), (Detection("pepsi", 0.91, 100, 50, 40, 80),), {"pepsi": 2}, {"inference": 250.0},
        window_started_at=time.monotonic(), frame_width=640, frame_height=480,
    )

    snap = controller.snapshot()
    assert snap["cart"]["source"] == "vision"
    assert snap["cart"]["items"] == [
        {"sku": "PEPSI-330", "name": "Pepsi 330ml", "quantity": 1, "unit_price": 12000, "subtotal": 12000}
    ]
    assert snap["session"]["removed_weight_g"] == 345.0
    vision_view = snap["vision"]
    assert vision_view["cart_state"]["baseline_counts"] == {"pepsi": 3}
    assert vision_view["cart_state"]["last_status"] == "applied"
    assert "camera 345 g vs scale 345 g" in vision_view["cart_state"]["last_detail"]
    assert vision_view["latest"]["detections"] == [{"label": "pepsi", "score": 0.91, "box": (230, 75, 60, 120)}]


def test_status_server_serves_published_snapshot():
    import json
    import urllib.request

    from gateway.status_server import StatusPublisher, start_status_server

    publisher = StatusPublisher(interval_seconds=0)
    publisher.maybe_publish(lambda: {"cart": {"total_quantity": 2}})
    server = start_status_server(publisher, 0, host="127.0.0.1")
    try:
        port = server.server_address[1]
        body = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=2))
        assert body["cart"] == {"total_quantity": 2}
        assert "published_at" in body
    finally:
        server.shutdown()


def test_empty_camera_cart_is_not_cancelled_when_the_scale_says_items_left(drinks):
    controller, bridge, backend, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)  # a Pepsi left the shelf...
    see(controller, vision, {"pepsi": 3})  # ...but the camera missed it (reading rejected)
    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    controller.poll_once()

    assert backend.finalize_calls == []
    assert backend.cancelled == []  # not given away
    assert controller.session is not None
    assert controller.hardware_status.latest_event == "session_needs_review"


def test_empty_camera_cart_with_untouched_shelf_is_cancelled(drinks):
    controller, bridge, backend, vision = build(drinks)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    see(controller, vision, {"pepsi": 3})
    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    controller.poll_once()
    assert backend.cancelled == [("s-1", "empty_cart")]
    assert controller.session is None


def finish(controller, bridge, vision, shelf):
    bridge.lines.append("DOOR:closed")
    controller.poll_once()
    see(controller, vision, shelf)  # final settled view after closing


def test_next_session_starts_from_the_shelf_the_last_one_left(drinks):
    controller, bridge, backend, vision = build(drinks, vision_final_wait_seconds=5.0)
    start_shopping(controller, bridge, vision, {"pepsi": 3, "milo": 1})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2, "milo": 1})
    finish(controller, bridge, vision, {"pepsi": 2, "milo": 1})
    assert controller.session is None

    # Next customer: the door opens and a Pepsi is out before the camera had a settled view.
    backend.session_response = SessionContext("s-2", "SES-2", "cab-1", "CAB-TEST", "tok", "authorized")
    controller.start_session_from_qr("tok")
    assert controller._vision_cart.baseline_counts == {"pepsi": 2, "milo": 1}
    assert controller._vision_cart.last_status == "baseline_carried_over"
    bridge.lines.append("DOOR:open")
    weigh(controller, bridge, 1310)
    see(controller, vision, {"pepsi": 1, "milo": 1})
    assert cart(controller) == {"PEPSI-330": 1}


def test_shelf_view_is_not_reused_when_the_weight_changed_in_between(drinks):
    controller, bridge, backend, vision = build(drinks, vision_final_wait_seconds=5.0)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    finish(controller, bridge, vision, {"pepsi": 2})

    weigh(controller, bridge, 2345)  # refilled between sessions
    backend.session_response = SessionContext("s-2", "SES-2", "cab-1", "CAB-TEST", "tok", "authorized")
    controller.start_session_from_qr("tok")
    assert controller._vision_cart.baseline_counts is None


def test_shelf_view_is_forgotten_when_the_final_reading_was_rejected(drinks):
    controller, bridge, backend, vision = build(drinks, vision_final_wait_seconds=5.0)
    start_shopping(controller, bridge, vision, {"pepsi": 3})
    weigh(controller, bridge, 1655)
    see(controller, vision, {"pepsi": 2})
    finish(controller, bridge, vision, {})  # dark frame: rejected, cart kept, shelf unknown
    assert controller.session is None

    backend.session_response = SessionContext("s-2", "SES-2", "cab-1", "CAB-TEST", "tok", "authorized")
    controller.start_session_from_qr("tok")
    assert controller._vision_cart.baseline_counts is None
