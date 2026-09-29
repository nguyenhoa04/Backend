import pytest

from gateway.models import SessionContext
from gateway.session_controller import SessionController

from tests.conftest import FakeBackend, FakeBridge, make_settings


def make_session() -> SessionContext:
    return SessionContext(
        session_id="s-1",
        session_code="SES-1",
        cabinet_id="cab-1",
        cabinet_code="CAB-TEST",
        qr_token="tok",
        status="authorized",
    )


@pytest.fixture
def rig(catalog):
    bridge = FakeBridge()
    backend = FakeBackend()
    backend.session_response = make_session()
    controller = SessionController(settings=make_settings(), bridge=bridge, backend=backend, catalog=catalog)
    return controller, bridge, backend


def pump(controller, bridge, *lines):
    bridge.lines.extend(lines)
    while bridge.lines:
        controller.poll_once()


def test_bootstrap_announces_device_and_requests_status(rig):
    controller, bridge, backend = rig
    controller.bootstrap()
    assert backend.event_types() == ["device_online"]
    assert "STATUS" in bridge.commands
    assert controller.hardware_status.is_online is True
    assert backend.hardware_status_pushes >= 1


def test_full_session_happy_path(rig):
    controller, bridge, backend = rig
    controller.bootstrap()
    pump(controller, bridge, "WEIGHT:1000", "WEIGHT:1000", "WEIGHT:1000")

    assert controller.start_session_from_qr("tok") is True
    assert "UNLOCK" in bridge.commands
    assert controller.hardware_status.lock_state == "unlocking"

    pump(
        controller,
        bridge,
        "LOCK:opened",
        "DOOR:open",
        "WEIGHT:650",
        "WEIGHT:650",
        "WEIGHT:650",
        "DOOR:closed",
    )
    # One more poll lets the finalize delay (0s in tests) elapse.
    controller.poll_once()

    assert backend.event_types() == [
        "device_online",
        "unlock_sent",
        "door_opened",
        "door_closed",
        "cart_ready",
    ]
    assert backend.events[-1]["payload_json"] == {"item_count": 1, "subtotal": 25000}
    assert len(backend.finalize_calls) == 1
    finalize = backend.finalize_calls[0]
    assert finalize["idempotency_key"] == "finalize-s-1"
    assert finalize["payload"]["items"][0]["sku"] == "OJ-330"
    assert finalize["payload"]["source"] == "raspberry_pi_gateway"
    assert finalize["payload"]["note"] == "uncertain_events=0"

    assert controller.session is None
    assert controller.hardware_status.active_session_id is None


def test_second_qr_is_ignored_while_session_active(rig):
    controller, _, backend = rig
    assert controller.start_session_from_qr("tok") is True
    assert controller.start_session_from_qr("tok-2") is False


def test_failed_backend_session_does_not_unlock(rig):
    controller, bridge, backend = rig
    backend.session_response = None
    assert controller.start_session_from_qr("tok") is False
    assert "UNLOCK" not in bridge.commands


def test_unlock_failure_reports_unlock_failed(catalog):
    bridge = FakeBridge(accept_commands=False)
    backend = FakeBackend()
    backend.session_response = make_session()
    controller = SessionController(settings=make_settings(), bridge=bridge, backend=backend, catalog=catalog)

    controller.start_session_from_qr("tok")
    assert backend.events[-1]["event_type"] == "unlock_failed"
    assert backend.events[-1]["payload_json"] == {"reason": "serial_unavailable"}
    assert controller.hardware_status.lock_state == "failed"


def test_lock_failed_message_reports_unlock_failed(rig):
    controller, bridge, backend = rig
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "LOCK:failed")
    assert backend.events[-1]["event_type"] == "unlock_failed"
    assert backend.events[-1]["payload_json"] == {"reason": "lock_failed"}


def test_empty_cart_cancels_the_session(rig):
    controller, bridge, backend = rig
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "DOOR:open", "DOOR:closed")
    controller.poll_once()
    assert backend.finalize_calls == []
    assert "cart_ready" not in backend.event_types()
    assert backend.cancelled == [("s-1", "empty_cart")]
    assert controller.session is None
    assert controller.start_session_from_qr("tok") is True  # the cabinet is free again


def test_empty_cart_cancel_failure_keeps_session_for_retry(rig):
    controller, bridge, backend = rig
    backend.accept_cancel = False
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "DOOR:open", "DOOR:closed")
    controller.poll_once()
    assert backend.cancelled == [("s-1", "empty_cart")]
    assert controller.session is not None

    backend.accept_cancel = True
    controller.force_finalize()
    assert controller.session is None


def test_bootstrap_cancels_sessions_left_open_by_a_previous_run(rig):
    controller, _, backend = rig
    backend.open_sessions = [{"id": "old-1", "status": "shopping"}, {"id": "old-2", "status": "pending_checkout"}]
    controller.bootstrap()
    assert backend.cancelled == [("old-1", "gateway_restarted"), ("old-2", "gateway_restarted")]


def test_failed_finalize_keeps_session_for_retry(rig):
    controller, bridge, backend = rig
    backend.accept_finalize = False
    pump(controller, bridge, "WEIGHT:1000", "WEIGHT:1000", "WEIGHT:1000")
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "DOOR:open", "WEIGHT:650", "WEIGHT:650", "WEIGHT:650", "DOOR:closed")
    controller.poll_once()

    assert len(backend.finalize_calls) == 1
    assert controller.session is not None
    assert controller.session.finalize_started is False
    assert controller.session.cart_ready_sent is True

    backend.accept_finalize = True
    controller.force_finalize()
    assert len(backend.finalize_calls) == 2
    assert backend.event_types().count("cart_ready") == 1
    assert controller.session is None


def test_uncertain_detection_counts_but_does_not_change_cart(rig):
    controller, bridge, backend = rig
    pump(controller, bridge, "WEIGHT:1000", "WEIGHT:1000", "WEIGHT:1000")
    controller.start_session_from_qr("tok")
    pump(controller, bridge, "WEIGHT:725", "WEIGHT:725", "WEIGHT:725")  # 275g matches nothing
    assert controller._cart.is_empty()
    assert controller._cart.uncertain_events == 1


def test_status_message_updates_hardware_state(rig):
    controller, bridge, _ = rig
    pump(controller, bridge, "STATUS:door=OPEN;lock=locked;relay=off;weight=12.5")
    status = controller.hardware_status
    assert (status.door_state, status.lock_state, status.relay_state) == ("open", "locked", "off")
    assert status.current_weight_g == 12.5
    assert status.latest_event == "status_sync"


def test_error_message_marks_sync_failed(rig):
    controller, bridge, _ = rig
    pump(controller, bridge, "ERROR:hx711 timeout")
    assert controller.hardware_status.sync_state == "failed"
    assert controller.hardware_status.sync_message == "hx711 timeout"


def test_heartbeat_marks_device_offline_once(catalog):
    bridge = FakeBridge()
    backend = FakeBackend()
    controller = SessionController(
        settings=make_settings(heartbeat_interval_seconds=0.0), bridge=bridge, backend=backend, catalog=catalog
    )
    controller.bootstrap()
    controller.poll_once()
    controller.poll_once()
    assert backend.event_types().count("device_offline") == 1
    assert controller.hardware_status.is_online is False
    assert "PING" in bridge.commands
