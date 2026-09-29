import httpx

from gateway.backend_client import BackendClient
from gateway.models import HardwareStatus

from tests.conftest import make_settings


def make_client(handler, **settings_overrides) -> BackendClient:
    settings = make_settings(**settings_overrides)
    client = BackendClient(settings)
    client._client = httpx.Client(
        base_url="http://backend.test/api/v1",
        transport=httpx.MockTransport(handler),
    )
    return client


def test_create_session_sends_device_headers_and_maps_response():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["headers"] = request.headers
        seen["body"] = request.read()
        return httpx.Response(
            201,
            json={"id": "s-1", "session_code": "SES-1", "cabinet_id": "cab-9", "cabinet_code": "CAB-TEST", "status": "authorized"},
        )

    client = make_client(handler)
    session = client.create_session_from_qr("qr-token")

    assert seen["path"] == "/api/v1/sessions/from-qr"
    assert seen["headers"]["X-Device-Code"] == "PI-CAB-TEST"
    assert seen["headers"]["X-Device-Key"] == "test-key"
    assert b'"cabinet_code":"CAB-TEST"' in seen["body"].replace(b" ", b"")
    assert session.session_id == "s-1"
    assert session.cabinet_id == "cab-9"
    assert session.qr_token == "qr-token"
    assert client.resolve_cabinet_id() == "cab-9"


def test_rejected_request_returns_none():
    client = make_client(lambda request: httpx.Response(409, json={"detail": "nope"}))
    assert client.create_session_from_qr("qr-token") is None


def test_network_errors_are_retried():
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) < 3:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler, http_retry_count=2)
    assert client.finalize_cart(session_id="s-1", payload={"items": []}, idempotency_key="k") == {"ok": True}
    assert len(attempts) == 3
    assert attempts[-1].headers["Idempotency-Key"] == "k"


def test_network_errors_give_up_after_retries():
    def handler(request):
        raise httpx.ConnectError("down", request=request)

    client = make_client(handler, http_retry_count=1)
    assert client.finalize_cart(session_id="s-1", payload={}, idempotency_key="k") is None


def test_telemetry_endpoints_tolerate_404_and_stop_probing():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(404)

    client = make_client(handler)
    payload = HardwareStatus(cabinet_code="CAB-TEST", device_code="PI-CAB-TEST").to_hardware_status_payload()
    assert client.send_hardware_status(payload) is False
    assert client.send_hardware_status(payload) is False
    assert client.send_weight_telemetry(payload) is False
    # The missing hardware-status endpoint is remembered; weight is a different path.
    assert calls == ["/api/v1/device-telemetry/hardware-status", "/api/v1/device-telemetry/weight"]


def test_telemetry_endpoint_success_is_not_memoized():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(202, json={})

    client = make_client(handler)
    assert client.send_weight_telemetry({}) is True
    assert client.send_weight_telemetry({}) is True
    assert len(calls) == 2


def test_resolve_cabinet_id_looks_up_cabinet_list_without_device_auth():
    seen = {}

    def handler(request):
        seen["headers"] = request.headers
        return httpx.Response(
            200,
            json={"items": [{"id": "other", "cabinet_code": "X", "device_code": "Y"}, {"id": "mine", "cabinet_code": "CAB-TEST", "device_code": "Z"}]},
        )

    client = make_client(handler, cabinet_id=None)
    assert client.resolve_cabinet_id() == "mine"
    assert "X-Device-Key" not in seen["headers"]


def test_device_event_payload():
    seen = {}

    def handler(request):
        seen["json"] = httpx.Response(200, content=request.read()).json()
        return httpx.Response(201, json={"id": "e-1"})

    client = make_client(handler)
    assert client.send_device_event(event_type="door_opened", session_id="s-1", correlation_id="c-1") is True
    assert seen["json"] == {
        "cabinet_id": "cab-1",
        "session_id": "s-1",
        "device_type": "raspberry_pi",
        "device_code": "PI-CAB-TEST",
        "event_type": "door_opened",
        "correlation_id": "c-1",
        "payload_json": None,
    }
