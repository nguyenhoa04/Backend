from __future__ import annotations

import json
import sys
from pathlib import Path
from uuid import UUID

import httpx

from app.core.security import create_access_token
from app.models.order import Order
from app.models.session_cart_snapshot import SessionCartSnapshot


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
        direct_loadcell_cart_enabled=True,
        direct_loadcell_empty_threshold_g=30.0,
        ai_fusion_enabled=False,
        ai_model_path=None,
        ai_camera_device=0,
        ai_confidence_threshold=0.80,
        ai_stable_frames=3,
        ai_observation_ttl_seconds=5.0,
        default_confidence=0.9,
        log_level="INFO",
    )


def _json_response(status_code: int, payload: dict) -> httpx.Response:
    return httpx.Response(status_code, json=payload)


def _settings_for_cabinet(queue_db_path: Path, *, cabinet, device_key: str) -> Settings:
    settings = _settings(queue_db_path)
    return Settings(
        **{
            **settings.__dict__,
            "device_code": cabinet.device_code,
            "device_key": device_key,
            "cabinet_code": cabinet.cabinet_code,
            "cabinet_id": str(cabinet.id),
        }
    )


def _auth_headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def _with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def _create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Pi Queue User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def _create_ready_session(client, *, user_id: str, cabinet, device_headers: dict[str, str]):
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet.cabinet_code},
        headers=_with_idempotency(_auth_headers(user_id), f"pi-queue-qr-{user_id}"),
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]

    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet.cabinet_code},
        headers=_with_idempotency(device_headers, f"pi-queue-session-{token}"),
    )
    assert session_response.status_code == 201
    session = session_response.json()

    for event_type in ("unlock_sent", "door_opened", "door_closed", "cart_ready"):
        event_response = client.post(
            "/api/v1/device-events",
            json={
                "cabinet_id": str(cabinet.id),
                "session_id": session["id"],
                "device_type": "raspberry_pi",
                "device_code": cabinet.device_code,
                "event_type": event_type,
                "correlation_id": f"pi-queue-{session['id']}-{event_type}",
                "payload_json": {"event_type": event_type},
            },
            headers=_with_idempotency(device_headers, f"pi-queue-event-{session['id']}-{event_type}"),
        )
        assert event_response.status_code == 201
    return session


def _forward_to_test_client(client, request: httpx.Request) -> httpx.Response:
    payload = json.loads(request.content.decode("utf-8")) if request.content else None
    response = client.request(
        request.method,
        request.url.path,
        json=payload,
        headers=dict(request.headers),
    )
    return httpx.Response(response.status_code, json=response.json(), request=request)


def _expected_snapshot_items(payload: dict) -> list[dict]:
    return [
        {
            "product_id": item.get("product_id"),
            "sku": item["sku"],
            "name": item["name"],
            "unit_price": item["unit_price"],
            "quantity": item["quantity"],
        }
        for item in payload["items"]
    ]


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


def test_queued_finalize_cart_lost_response_replay_does_not_duplicate_backend_side_effects(
    tmp_path: Path,
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    db_session,
) -> None:
    user = _create_user(client, "pi-queue-finalize@example.com", "0917000001")
    cabinet = cabinet_factory(cabinet_code="CAB-PI-QUEUE-001")
    device_headers = device_headers_for_cabinet(cabinet)
    session = _create_ready_session(client, user_id=user["id"], cabinet=cabinet, device_headers=device_headers)

    db_path = tmp_path / "pi_queue.db"
    settings = _settings_for_cabinet(
        db_path,
        cabinet=cabinet,
        device_key=device_headers["X-Device-Key"],
    )
    queue = DurableQueue(db_path)
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        response = _forward_to_test_client(client, request)
        if call_count == 1:
            assert response.status_code == 201
            raise httpx.ReadTimeout("backend processed the request but response was lost", request=request)
        return response

    pi_client = BackendClient(
        settings,
        client=httpx.Client(
            base_url=f"{settings.backend_base_url}/api/v1",
            transport=httpx.MockTransport(handler),
        ),
        queue=queue,
    )
    payload = {
        "source": "raspberry_pi_gateway",
        "confidence": 0.95,
        "items": [
            {
                "sku": "SKU-QUEUE",
                "name": "Queued Juice",
                "unit_price": "12000.00",
                "quantity": 2,
            }
        ],
    }

    first_response = pi_client.finalize_cart(
        session_id=session["id"],
        payload=payload,
        idempotency_key=f"finalize-{session['id']}",
    )
    assert first_response is None
    assert queue.count_by_status("pending") == 1

    assert pi_client.sync_pending_queue() == 1

    orders = db_session.query(Order).filter(Order.session_id == UUID(session["id"])).all()
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )
    queue_item = queue.get_latest_by_idempotency_key(f"finalize-{session['id']}")

    assert call_count == 2
    assert queue_item is not None
    assert queue_item.status == "sent"
    assert queue_item.ack_response is not None
    assert queue_item.headers["X-Correlation-ID"] == queue_item.correlation_id
    assert len(orders) == 1
    assert len(snapshots) == 1
    assert snapshots[0].items_json == _expected_snapshot_items(payload)
