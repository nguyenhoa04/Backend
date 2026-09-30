from __future__ import annotations

from app.models.device_event import DeviceEvent
from app.models.order_item import OrderItem
from app.models.session_cart import SessionCart
from test_loadcell_flow import (
    finalize_cart,
    open_shopping_session,
    seed_demo_inventory,
    send_device_event,
)


def _event_payload(cabinet, session_id: str, event_id: str) -> dict:
    return {
        "cabinet_id": str(cabinet.id),
        "session_id": session_id,
        "device_type": "raspberry_pi",
        "device_code": cabinet.device_code,
        "event_type": "product_interaction",
        "correlation_id": event_id,
        "payload_json": {
            "event_id": event_id,
            "action": "PICKUP",
            "status": "CONFIRMED",
            "sku_id": "pepsi_can_330ml",
            "track_id": 27,
            "source_shelf": "shelf_2",
            "destination_shelf": None,
            "expected_shelf": "shelf_2",
            "placement_status": "CORRECT",
            "vision_confidence": 0.93,
            "weight_delta_g": -346.0,
            "expected_weight_g": 345.0,
            "weight_match_score": 0.93,
            "timestamp_monotonic": 123.4,
            "evidence": {},
        },
    }


def test_duplicate_product_event_mutates_backend_cart_once(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-FUSION-IDEMPOTENT")
    seed_demo_inventory(db_session, cabinet)
    user = user_factory()
    headers = device_headers_for_cabinet(cabinet)
    session = open_shopping_session(client, cabinet, str(user.id), headers)
    event_id = "fusion-event-pepsi-001"
    payload = _event_payload(cabinet, session["id"], event_id)

    first = client.post(
        "/api/v1/device-events",
        json=payload,
        headers={**headers, "Idempotency-Key": "request-attempt-1"},
    )
    retry = client.post(
        "/api/v1/device-events",
        json=payload,
        headers={**headers, "Idempotency-Key": "request-attempt-2"},
    )

    assert first.status_code == 201, first.text
    assert retry.status_code == 201, retry.text
    cart = db_session.query(SessionCart).one()
    assert cart.total_quantity == 1
    assert [(item.sku_snapshot, item.quantity) for item in cart.items] == [
        ("pepsi_can_330ml", 1)
    ]
    assert (
        db_session.query(DeviceEvent)
        .filter(DeviceEvent.correlation_id == event_id)
        .count()
        == 1
    )


def test_unresolved_product_event_cannot_mutate_backend_cart(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-FUSION-UNRESOLVED")
    seed_demo_inventory(db_session, cabinet)
    user = user_factory()
    headers = device_headers_for_cabinet(cabinet)
    session = open_shopping_session(client, cabinet, str(user.id), headers)
    payload = _event_payload(cabinet, session["id"], "fusion-unresolved-001")
    payload["payload_json"]["status"] = "UNRESOLVED"

    response = client.post(
        "/api/v1/device-events",
        json=payload,
        headers={**headers, "Idempotency-Key": "unresolved-attempt-1"},
    )

    assert response.status_code == 400
    assert db_session.query(SessionCart).count() == 0


def test_sku_only_finalize_uses_backend_product_metadata(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-SKU-ONLY-FINALIZE")
    seed_demo_inventory(db_session, cabinet)
    user = user_factory()
    headers = device_headers_for_cabinet(cabinet)
    session = open_shopping_session(client, cabinet, str(user.id), headers)

    product_event = client.post(
        "/api/v1/device-events",
        json=_event_payload(cabinet, session["id"], "sku-only-pickup-001"),
        headers={**headers, "Idempotency-Key": "sku-only-pickup-request"},
    )
    assert product_event.status_code == 201, product_event.text
    send_device_event(client, str(cabinet.id), session["id"], "door_closed", headers)
    send_device_event(client, str(cabinet.id), session["id"], "cart_ready", headers)

    response = finalize_cart(
        client,
        session["id"],
        headers,
        items=[{"sku": "pepsi_can_330ml", "quantity": 1}],
        key="sku-only-finalize",
    )

    assert response.status_code == 201, response.text
    item = db_session.query(OrderItem).one()
    assert item.sku_snapshot == "pepsi_can_330ml"
    assert item.product_name_snapshot == "Pepsi lon 330ml"
    assert int(item.unit_price) == 12000
