from __future__ import annotations

import sys
from pathlib import Path

import httpx


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PI_GATEWAY_ROOT = PROJECT_ROOT / "pi_gateway"
sys.path.insert(0, str(PI_GATEWAY_ROOT))

from backend_client import BackendClient  # noqa: E402
from config import Settings  # noqa: E402
from durable_queue import DurableQueue  # noqa: E402
from models import HardwareStatus  # noqa: E402


def _settings(queue_db_path: Path) -> Settings:
    return Settings(
        backend_base_url="http://backend.test",
        device_code="PI-CAB-001",
        device_key="secret",
        cabinet_code="CAB-001",
        cabinet_id="cabinet-1",
        serial_port="/dev/null",
        baud_rate=115200,
        serial_timeout_seconds=0.5,
        serial_reconnect_delay_seconds=1.0,
        http_timeout_seconds=1.0,
        http_retry_count=0,
        http_retry_delay_seconds=0.0,
        queue_db_path=str(queue_db_path),
        queue_sync_batch_size=50,
        queue_max_attempts=None,
        queue_retry_delay_seconds=0.0,
        hardware_status_interval_seconds=5.0,
        weight_telemetry_interval_seconds=2.0,
        temp_cart_push_interval_seconds=3.0,
        session_finalize_delay_seconds=2.0,
        heartbeat_interval_seconds=15.0,
        stable_window_size=8,
        stable_max_spread_g=6.0,
        min_noise_delta_g=8.0,
        min_significant_delta_g=45.0,
        max_delta_g=3000.0,
        detection_cooldown_seconds=1.5,
        max_match_quantity=3,
        default_confidence=0.9,
        log_level="INFO",
    )


def _json_response(status_code: int, payload: dict) -> httpx.Response:
    return httpx.Response(status_code, json=payload)


def test_durable_queue_persists_pending_items_across_instances(tmp_path: Path) -> None:
    db_path = tmp_path / "pi_queue.db"
    queue = DurableQueue(db_path)

    queue.enqueue(
        item_type="device_event:door_opened",
        endpoint="/device-events",
        payload={"event_type": "door_opened"},
        headers={"Idempotency-Key": "idem-1", "X-Correlation-ID": "corr-1"},
        idempotency_key="idem-1",
        correlation_id="corr-1",
        session_id="session-1",
        device_id="PI-CAB-001",
        cabinet_id="cabinet-1",
    )

    reloaded_queue = DurableQueue(db_path)
    items = reloaded_queue.list_due()

    assert len(items) == 1
    assert items[0].status == "pending"
    assert items[0].correlation_id == "corr-1"
    assert items[0].idempotency_key == "idem-1"


def test_device_event_is_queued_with_correlation_and_idempotency_headers(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _json_response(201, {"id": "event-1"})

    db_path = tmp_path / "pi_queue.db"
    settings = _settings(db_path)
    queue = DurableQueue(db_path)
    client = BackendClient(
        settings,
        client=httpx.Client(
            base_url=f"{settings.backend_base_url}/api/v1",
            transport=httpx.MockTransport(handler),
        ),
        queue=queue,
    )

    assert client.send_device_event(
        event_type="door_opened",
        session_id="session-1",
        payload_json={"door_state": "open"},
        correlation_id="corr-device-1",
    )

    items = queue.list_all()
    assert len(items) == 1
    assert items[0].status == "sent"
    assert items[0].correlation_id == "corr-device-1"
    assert items[0].payload["correlation_id"] == "corr-device-1"
    assert items[0].payload["payload_json"]["correlation_id"] == "corr-device-1"
    assert requests[0].headers["X-Correlation-ID"] == "corr-device-1"
    assert requests[0].headers["Idempotency-Key"].startswith("device_event:door_opened:")


def test_pending_item_replays_after_backend_timeout(tmp_path: Path) -> None:
    db_path = tmp_path / "pi_queue.db"
    settings = _settings(db_path)
    queue = DurableQueue(db_path)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    first_client = BackendClient(
        settings,
        client=httpx.Client(
            base_url=f"{settings.backend_base_url}/api/v1",
            transport=httpx.MockTransport(timeout_handler),
        ),
        queue=queue,
    )

    status = HardwareStatus(
        cabinet_code="CAB-001",
        cabinet_id="cabinet-1",
        device_code="PI-CAB-001",
        active_session_id="session-1",
        current_weight_g=123.45,
    )
    assert first_client.send_weight_telemetry(status)
    assert queue.count_by_status("pending") == 1

    replay_client = BackendClient(
        settings,
        client=httpx.Client(
            base_url=f"{settings.backend_base_url}/api/v1",
            transport=httpx.MockTransport(lambda request: _json_response(201, {"id": "telemetry-1"})),
        ),
        queue=queue,
    )

    assert replay_client.sync_pending_queue() == 1
    assert queue.count_by_status("sent") == 1
    assert queue.count_by_status("pending") == 0


def test_finalize_cart_reuses_pending_item_for_same_idempotency_key(tmp_path: Path) -> None:
    db_path = tmp_path / "pi_queue.db"
    settings = _settings(db_path)
    queue = DurableQueue(db_path)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("lost response", request=request)

    client = BackendClient(
        settings,
        client=httpx.Client(
            base_url=f"{settings.backend_base_url}/api/v1",
            transport=httpx.MockTransport(timeout_handler),
        ),
        queue=queue,
    )
    payload = {"items": [{"sku": "SKU-1", "quantity": 1, "unit_price": 1000}], "source": "raspberry_pi_gateway"}

    assert client.finalize_cart(session_id="session-1", payload=payload, idempotency_key="finalize-session-1") is None
    assert client.finalize_cart(session_id="session-1", payload=payload, idempotency_key="finalize-session-1") is None

    assert queue.count_all() == 1
    item = queue.get_latest_by_idempotency_key("finalize-session-1")
    assert item is not None
    assert item.endpoint == "/sessions/session-1/finalize-cart"
    assert item.status == "pending"
