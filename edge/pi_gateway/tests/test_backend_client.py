from types import SimpleNamespace

import httpx

from backend_client import BackendClient
from durable_queue import DurableQueue


def test_resolve_cabinet_id_uses_authenticated_device_identity(tmp_path):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.path == "/api/v1/device/cabinet"
        assert request.headers["X-Device-Code"] == "PI-CAB-SECURE"
        assert request.headers["X-Device-Key"] == "cabinet-secret"
        return httpx.Response(
            200,
            json={
                "id": "b232bc19-f8a5-4853-8449-725719704b61",
                "cabinet_code": "CAB-SECURE",
            },
        )

    settings = SimpleNamespace(
        backend_base_url="http://backend.test",
        http_timeout_seconds=1.0,
        cabinet_id=None,
        cabinet_code="CAB-SECURE",
        device_code="PI-CAB-SECURE",
        device_key="cabinet-secret",
        http_retry_count=0,
        http_retry_delay_seconds=0.0,
    )
    http_client = httpx.Client(
        base_url="http://backend.test/api/v1",
        transport=httpx.MockTransport(handler),
    )
    backend = BackendClient(
        settings,
        client=http_client,
        queue=DurableQueue(str(tmp_path / "queue.db")),
    )

    expected_id = "b232bc19-f8a5-4853-8449-725719704b61"
    assert backend.resolve_cabinet_id() == expected_id
    assert backend.resolve_cabinet_id() == expected_id
    assert len(requests) == 1

    http_client.close()
