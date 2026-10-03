import asyncio
import time
from uuid import UUID

import pytest

from app.core.security import create_access_token
from app.models.device_event import DeviceEvent
from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.models.session_cart import SessionCart
from app.services.session_cart_realtime import SessionCartRealtimeService, session_cart_realtime
from app.services.session_cart_service import SessionCartService
from test_product_interaction_bundles import shopping, send
from test_product_interaction_events import _event_payload


def test_product_event_immediately_commits_and_broadcasts_trace_without_temp_cart(client, shopping, db_session, caplog):
    caplog.set_level("INFO")
    cabinet, user, headers, session = shopping
    payload = _event_payload(cabinet, session, "traced-pickup")
    now = time.time() * 1000
    payload["payload_json"]["evidence"] = {"latency_trace": {
        "physical_trigger_at_unix_ms": now - 800,
        "weight_event_created_at_unix_ms": now - 300,
        "vision_completed_at_unix_ms": now - 100,
        "fusion_confirmed_at_unix_ms": now - 90,
        "outbox_queued_at_unix_ms": now - 80,
    }}
    with client.websocket_connect(f"/api/v1/ws/sessions/{session}/temp-cart") as socket:
        socket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
        assert socket.receive_json()["type"] == "temp_cart.connected"
        response = client.post("/api/v1/device-events", json=payload,
                               headers={**headers, "Idempotency-Key": "trace-pickup", "X-Pi-HTTP-Send-Started-Ms": str(now)})
        assert response.status_code == 201, response.text
        message = socket.receive_json()
        assert message["type"] == "temp_cart.updated"
        assert message["data"] == message["cart"]
        assert message["cart"]["total_quantity"] == 1
        assert message["cart"]["subtotal"] == 12000
        trace = message["trace"]
        assert trace["event_id"] == "traced-pickup"
        assert trace["http_send_started_at_unix_ms"] == now
        assert trace["backend_received_at_unix_ms"] <= trace["backend_cart_committed_at_unix_ms"] <= trace["websocket_broadcast_at_unix_ms"]
        assert trace["fusion_to_backend_ms"] >= 90
        db_session.expire_all()
        assert db_session.query(SessionCart).one().total_quantity == 1
    assert "LATENCY_TRACE event=traced-pickup" in caplog.text


def test_matching_fallback_does_not_duplicate_ws_and_stale_snapshot_cannot_overwrite(client, shopping, db_session, monkeypatch):
    _, user, headers, session = shopping
    assert send(client, shopping, "authoritative").status_code == 201
    broadcasts = []
    async def broadcast(*args, **kwargs):
        broadcasts.append(args)
    monkeypatch.setattr(session_cart_realtime, "broadcast", broadcast)
    snapshot = {"session_id": session, "snapshot_version": "fallback-1", "total_quantity": 1,
                "items": [{"sku": "pepsi_can_330ml", "quantity": 1}]}
    assert client.post("/api/v1/device-telemetry/temp-cart", json=snapshot, headers=headers).status_code == 200
    assert broadcasts == []
    snapshot.update(snapshot_version="stale", total_quantity=0, items=[])
    assert client.post("/api/v1/device-telemetry/temp-cart", json=snapshot, headers=headers).status_code == 409
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 1
    latest = client.get(f"/api/v1/device-telemetry/sessions/{session}/temp-cart",
                        headers={"Authorization": f"Bearer {create_access_token(str(user.id))}"})
    assert latest.status_code == 200, latest.text
    assert latest.json()["total_quantity"] == 1
    assert latest.json()["snapshot_version"] == "event:authoritative"
    assert SessionCartService(db_session).get_response(UUID(session)).snapshot_version == "event:authoritative"


def test_restart_after_product_commit_recovers_processing_idempotency_without_double_apply(client, shopping, db_session):
    cabinet, _, headers, session = shopping
    payload = _event_payload(cabinet, session, "committed-before-restart")
    request_headers = {**headers, "Idempotency-Key": "committed-before-restart"}
    assert client.post("/api/v1/device-events", json=payload, headers=request_headers).status_code == 201
    record = db_session.query(IdempotencyKey).filter_by(key="committed-before-restart").one()
    record.status = IdempotencyKeyStatus.PROCESSING
    record.response_body = None
    db_session.commit()
    # This is the durable state left when power is lost after the cart/event
    # transaction but before completing the HTTP idempotency response.
    response = client.post("/api/v1/device-events", json=payload, headers=request_headers)
    assert response.status_code == 201, response.text
    assert client.post("/api/v1/device-events", json=payload, headers=request_headers).status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 1
    assert db_session.query(DeviceEvent).filter_by(correlation_id="committed-before-restart").count() == 1
    assert db_session.query(IdempotencyKey).filter_by(key="committed-before-restart").one().status == IdempotencyKeyStatus.COMPLETED


def test_conflicting_replay_cannot_recover_a_processing_idempotency_record(client, shopping, db_session):
    cabinet, _, headers, session = shopping
    payload = _event_payload(cabinet, session, "same-key")
    request_headers = {**headers, "Idempotency-Key": "same-key"}
    assert client.post("/api/v1/device-events", json=payload, headers=request_headers).status_code == 201
    record = db_session.query(IdempotencyKey).filter_by(key="same-key").one()
    record.status = IdempotencyKeyStatus.PROCESSING
    db_session.commit()
    payload["payload_json"]["quantity"] = 2
    assert client.post("/api/v1/device-events", json=payload, headers=request_headers).status_code == 409
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 1


def test_slow_websocket_does_not_block_other_subscribers_forever(shopping, db_session):
    async def scenario():
        _, _, _, session = shopping
        from app.schemas.temp_cart_telemetry import TempCartTelemetryResponse
        from datetime import datetime, timezone
        snapshot = TempCartTelemetryResponse(session_id=UUID(session), snapshot_version="one", total_quantity=0,
                                             subtotal=0, updated_at=datetime.now(timezone.utc), items=[])
        service = SessionCartRealtimeService()
        delivered = []
        class FastSocket:
            async def send_json(self, event):
                delivered.append(event)
        class SlowSocket:
            async def send_json(self, event):
                await asyncio.Event().wait()
        fast, slow = FastSocket(), SlowSocket()
        await service.subscribe(snapshot.session_id, fast)
        await service.subscribe(snapshot.session_id, slow)
        await asyncio.wait_for(service.broadcast(snapshot), timeout=1)
        assert len(delivered) == 1
        assert slow not in service._connections[snapshot.session_id]
    asyncio.run(scenario())


@pytest.mark.parametrize("bad_trace", ["broken", {"physical_trigger_at_unix_ms": "invalid"}, {"physical_trigger_at_unix_ms": None}])
def test_malformed_optional_trace_does_not_break_cart_commit(client, shopping, bad_trace):
    cabinet, _, headers, session = shopping
    payload = _event_payload(cabinet, session, "invalid-trace")
    payload["payload_json"]["evidence"] = {"latency_trace": bad_trace}
    response = client.post("/api/v1/device-events", json=payload,
                           headers={**headers, "Idempotency-Key": "invalid-trace"})
    assert response.status_code == 201, response.text
