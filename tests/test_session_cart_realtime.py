from __future__ import annotations

from uuid import uuid4

from app.core.security import create_access_token
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus


def _create_session(db_session, cabinet, user) -> ShoppingSession:
    session = ShoppingSession(
        session_code=f"WS-{uuid4().hex[:12].upper()}",
        user_id=user.id,
        cabinet_id=cabinet.id,
        status=ShoppingSessionStatus.SHOPPING,
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def test_temp_cart_websocket_pushes_device_update(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-WS-001")
    user = user_factory(email="cart-ws@example.com")
    session = _create_session(db_session, cabinet, user)

    with client.websocket_connect(
        f"/api/v1/ws/sessions/{session.id}/temp-cart"
    ) as websocket:
        websocket.send_json(
            {
                "type": "authenticate",
                "access_token": create_access_token(str(user.id)),
            }
        )
        connected = websocket.receive_json()
        assert connected == {
            "type": "temp_cart.connected",
            "session_id": str(session.id),
        }

        response = client.post(
            "/api/v1/device-telemetry/temp-cart",
            headers=device_headers_for_cabinet(cabinet),
            json={
                "session_id": str(session.id),
                "snapshot_version": "ws-v1",
                "total_quantity": 1,
                "items": [
                    {
                        "sku": "milo",
                        "name": "Milo",
                        "quantity": 1,
                        "unit_price": 12000,
                        "unit_weight_grams": 110.0,
                    }
                ],
            },
        )
        assert response.status_code == 200, response.text

        event = websocket.receive_json()
        assert event["type"] == "temp_cart.updated"
        assert event["data"]["session_id"] == str(session.id)
        assert event["data"]["snapshot_version"] == "ws-v1"
        assert event["data"]["total_quantity"] == 1
        assert event["data"]["subtotal"] == 12000
        assert event["data"]["items"][0]["sku"] == "milo"


def test_temp_cart_websocket_rejects_a_different_customer(
    client,
    cabinet_factory,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-WS-002")
    owner = user_factory(email="cart-owner@example.com")
    stranger = user_factory(email="cart-stranger@example.com")
    session = _create_session(db_session, cabinet, owner)

    with client.websocket_connect(
        f"/api/v1/ws/sessions/{session.id}/temp-cart"
    ) as websocket:
        websocket.send_json(
            {
                "type": "authenticate",
                "access_token": create_access_token(str(stranger.id)),
            }
        )
        event = websocket.receive_json()
        assert event == {
            "type": "error",
            "message": "You cannot access this shopping cart.",
        }
