from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.core.security import create_access_token
from app.models.session_cart import SessionCart
from app.schemas.temp_cart_telemetry import TempCartTelemetryRequest, TempCartTelemetryResponse
from app.services.session_cart_service import SessionCartService
from app.services.temp_cart_telemetry_store import TempCartTelemetryStore, temp_cart_telemetry_store
from test_product_interaction_bundles import shopping, send


UTC_TIME = datetime(2026, 10, 3, 11, 7, 58, tzinfo=timezone.utc)


@pytest.mark.parametrize("value", [
    UTC_TIME.replace(tzinfo=None), UTC_TIME,
    UTC_TIME.astimezone(timezone(timedelta(hours=7))),
])
def test_every_temp_cart_response_normalizes_timestamps_to_utc(value):
    response = TempCartTelemetryResponse(
        session_id=uuid4(), snapshot_version="fallback", total_quantity=0,
        subtotal=0, updated_at=value, items=[],
    )
    assert response.updated_at == UTC_TIME
    assert response.updated_at.tzinfo == timezone.utc
    assert response.model_dump(mode="json")["updated_at"] == "2026-10-03T11:07:58Z"


def test_naive_sqlite_cart_is_utc_in_service_rest_and_reconnect_snapshot(
    client, shopping, db_session,
):
    _, user, _, session_id = shopping
    assert send(client, shopping, "utc-pickup").status_code == 201
    cart = db_session.query(SessionCart).one()
    cart.updated_at = UTC_TIME.replace(tzinfo=None)
    db_session.commit()
    db_session.expire_all()
    assert db_session.query(SessionCart).one().updated_at.tzinfo is None
    snapshot = SessionCartService(db_session).get_response(UUID(session_id))
    assert snapshot.updated_at == UTC_TIME
    assert snapshot.updated_at.tzinfo == timezone.utc
    # A later cached fallback must not displace the persisted authoritative cart.
    temp_cart_telemetry_store.upsert(TempCartTelemetryRequest(
        session_id=UUID(session_id), snapshot_version="stale-fallback", total_quantity=0, items=[],
    ))
    try:
        response = client.get(
            f"/api/v1/device-telemetry/sessions/{session_id}/temp-cart",
            headers={"Authorization": f"Bearer {create_access_token(str(user.id))}"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["updated_at"] == "2026-10-03T11:07:58Z"
        assert response.json()["snapshot_version"] == "event:utc-pickup"
        for _ in range(2):  # Same UTC representation on initial connect and reconnect.
            with client.websocket_connect(f"/api/v1/ws/sessions/{session_id}/temp-cart") as socket:
                socket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
                assert socket.receive_json()["type"] == "temp_cart.connected"
                initial = socket.receive_json()
                assert initial["type"] == "temp_cart.snapshot"
                assert initial["data"] == response.json()
    finally:
        temp_cart_telemetry_store.clear_session(UUID(session_id))


def test_pickup_and_return_broadcast_utc_cart_before_checkout(client, shopping, db_session, caplog):
    caplog.set_level("INFO")
    _, user, _, session_id = shopping
    with client.websocket_connect(f"/api/v1/ws/sessions/{session_id}/temp-cart") as socket:
        socket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
        assert socket.receive_json()["type"] == "temp_cart.connected"
        timestamps = []
        for action, quantity in [("PICKUP", 1), ("RETURN", 0)]:
            response = send(client, shopping, f"utc-{action}", action=action)
            assert response.status_code == 201, response.text
            event = socket.receive_json()
            assert event["type"] == "temp_cart.updated"
            assert event["cart"] == event["data"]
            assert event["cart"]["total_quantity"] == quantity
            raw_timestamp = event["cart"]["updated_at"]
            timestamp = datetime.fromisoformat(raw_timestamp)
            assert timestamp.tzinfo is not None and timestamp.utcoffset() == timedelta(0)
            timestamps.append(timestamp)
            assert (f"WS_CART_BROADCAST session={session_id} quantity={quantity} "
                    f"updated_at={timestamp.isoformat()} subscribers=1") in caplog.text
            db_session.expire_all()
            cart = db_session.query(SessionCart).one()
            assert cart.source == "pi_event"
            assert cart.total_quantity == quantity
        assert timestamps[1] >= timestamps[0]  # Same-second interactions must remain valid.


def test_legacy_telemetry_fallback_response_is_also_utc():
    store = TempCartTelemetryStore()
    session_id = uuid4()
    store.upsert(TempCartTelemetryRequest(
        session_id=session_id, snapshot_version="legacy", total_quantity=0, items=[],
    ))
    store._by_session_id[session_id].updated_at = UTC_TIME.replace(tzinfo=None)
    response = store.get_latest(session_id)
    assert response.updated_at == UTC_TIME
    assert response.model_dump(mode="json")["updated_at"] == "2026-10-03T11:07:58Z"
