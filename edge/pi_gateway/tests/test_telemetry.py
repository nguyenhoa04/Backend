from gateway.models import HardwareStatus, SessionContext
from gateway.telemetry_service import TelemetryService
from gateway.temp_cart import TempCart

from tests.conftest import FakeBackend, make_settings


def make_status() -> HardwareStatus:
    status = HardwareStatus(cabinet_code="CAB-TEST", device_code="PI-CAB-TEST")
    status.touch()
    return status


def make_session() -> SessionContext:
    return SessionContext(
        session_id="s-1",
        session_code="SES-1",
        cabinet_id="cab-1",
        cabinet_code="CAB-TEST",
        qr_token="tok",
        status="authorized",
    )


def slow_settings():
    return make_settings(
        hardware_status_interval_seconds=3600,
        weight_telemetry_interval_seconds=3600,
        temp_cart_push_interval_seconds=3600,
    )


def test_first_push_sends_status_but_skips_weight_until_known():
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    telemetry.push_if_needed(hardware_status=make_status(), session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 1
    assert backend.weight_pushes == 0
    assert backend.cart_pushes == []


def test_unchanged_payload_is_not_resent_within_interval():
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    status = make_status()
    status.current_weight_g = 100.0
    for _ in range(3):
        telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 1
    assert backend.weight_pushes == 1


def test_changed_payload_is_sent_immediately():
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    status = make_status()
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    status.door_state = "open"
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 2


def test_force_flags_resend_unchanged_payloads():
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    status = make_status()
    status.current_weight_g = 100.0
    session = make_session()
    cart = TempCart()
    telemetry.push_if_needed(hardware_status=status, session=session, cart=cart)
    telemetry.push_if_needed(
        hardware_status=status, session=session, cart=cart, force_status=True, force_weight=True, force_cart=True
    )
    assert backend.hardware_status_pushes == 2
    assert backend.weight_pushes == 2
    assert len(backend.cart_pushes) == 2


def test_cart_snapshot_version_tracks_contents(catalog):
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    cart = TempCart()
    cart.add_item(catalog.get_by_sku("OJ-330"), 2)
    telemetry.push_if_needed(hardware_status=make_status(), session=make_session(), cart=cart)
    payload = backend.cart_pushes[-1]
    assert payload["snapshot_version"] == "s-1:2:50000:0"
    assert payload["total_quantity"] == 2


class FailingBackend(FakeBackend):
    def send_hardware_status(self, payload) -> bool:
        self.hardware_status_pushes += 1
        return False


def test_failed_push_waits_for_interval_instead_of_retrying_every_loop():
    backend = FailingBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    status = make_status()
    for i in range(20):
        status.door_state = f"state-{i}"  # payload changes every loop
        telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 1


def test_background_sender_delivers_latest_payload():
    import threading

    delivered = threading.Event()

    class RecordingBackend(FakeBackend):
        def send_hardware_status(self, payload) -> bool:
            self.last_payload = payload
            delivered.set()
            return True

    backend = RecordingBackend()
    telemetry = TelemetryService(slow_settings(), backend, background=True)
    status = make_status()
    status.door_state = "open"
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert delivered.wait(2.0)
    assert backend.last_payload["door_state"] == "open"


def test_noise_and_timestamps_alone_do_not_trigger_pushes():
    backend = FakeBackend()
    telemetry = TelemetryService(slow_settings(), backend)
    status = make_status()
    for i in range(50):
        status.touch()
        status.current_weight_g = 1000.0 + (i % 3)
        telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 1
    assert backend.weight_pushes == 1

    status.stable_weight_g = 650.0  # weight changes wait for the interval or a forced push
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.weight_pushes == 1
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart(), force_weight=True)
    assert backend.weight_pushes == 2

    status.door_state = "open"  # door/lock changes still go out immediately
    telemetry.push_if_needed(hardware_status=status, session=None, cart=TempCart())
    assert backend.hardware_status_pushes == 2
