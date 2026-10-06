from types import SimpleNamespace

import httpx
import pytest
import threading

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


@pytest.mark.parametrize("items,expected", [
    ([{"sku": "th_true_milk_110ml", "quantity": 0}], {"shelf_1": {"th_true_milk_110ml": 0}}),
    ([{"sku": "th_true_milk_110ml", "quantity": 1}], {"shelf_1": {"th_true_milk_110ml": 1}}),
    ([], None),
    ([{"sku": "th_true_milk_110ml", "quantity": -1}], None),
    ([{"sku": "th_true_milk_110ml", "quantity": True}], None),
    ([{"sku": "th_true_milk_110ml", "quantity": 1}, {"sku": "th_true_milk_110ml", "quantity": 1}], None),
])
def test_backend_inventory_reads_active_skus_and_validates_stock(tmp_path, items, expected):
    def handler(request):
        assert request.url.path == "/api/v1/device/inventory"
        assert request.url.params.get_list("sku") == ["th_true_milk_110ml"]
        assert request.url.params.get("include_weight_calibration") == "true"
        assert request.headers["X-Device-Key"] == "cabinet-secret"
        return httpx.Response(200, json={"cabinet_id": "cabinet-1", "items": items})
    settings = SimpleNamespace(
        cabinet_id="cabinet-1", device_code="PI-1", device_key="cabinet-secret",
        cabinet_code="CAB-1", http_retry_count=0, http_retry_delay_seconds=0,
    )
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        result = backend.request_shelf_inventory({"shelf_1": ("th_true_milk_110ml",)}).result(timeout=2)
        assert result == expected


def test_backend_inventory_carries_weight_metadata_without_changing_count_mapping(tmp_path):
    calibration = {"unit_weight_grams": 64, "weight_tolerance_grams": 7,
                   "weight_mean_grams": 64, "weight_sample_count": 20}
    def handler(request):
        return httpx.Response(200, json={"items": [{"sku": "nabati_cheese_50g", "quantity": 1,
                                                   "weight_calibration": calibration}]})
    settings = SimpleNamespace(cabinet_id="cabinet-1", device_code="PI-1", device_key="key",
                               cabinet_code="CAB-1", http_retry_count=0, http_retry_delay_seconds=0)
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        result = backend.request_shelf_inventory({"shelf_2": ("nabati_cheese_50g",)}).result(timeout=2)
    assert result == {"shelf_2": {"nabati_cheese_50g": 1}}
    assert result.weight_calibration == {"nabati_cheese_50g": calibration}


def test_backend_stock_request_does_not_block_gateway_thread(tmp_path):
    release = threading.Event()
    entered = threading.Event()
    def handler(request):
        entered.set()
        assert release.wait(timeout=2)
        return httpx.Response(503)
    settings = SimpleNamespace(
        cabinet_id="cabinet-1", device_code="PI-1", device_key="key",
        cabinet_code="CAB-1", http_retry_count=0, http_retry_delay_seconds=0,
    )
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        pending = backend.request_shelf_inventory({"shelf_1": ("th_true_milk_110ml",)})
        try:
            assert entered.wait(timeout=2)
            assert not pending.done()
        finally:
            release.set()
        assert pending.result(timeout=2) is None
