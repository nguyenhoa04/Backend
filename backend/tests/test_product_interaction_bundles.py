from __future__ import annotations

import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.session_cart import SessionCart
from app.models.order import Order
from app.models.cabinet_inventory import CabinetInventory
from test_loadcell_flow import open_shopping_session, seed_demo_inventory, send_device_event, finalize_cart
from test_product_interaction_events import _event_payload


MILO = "milo_180ml"
PEPSI = "pepsi_can_330ml"


@pytest.fixture
def shopping(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session):
    cabinet = cabinet_factory()
    seed_demo_inventory(db_session, cabinet)
    user = user_factory()
    headers = device_headers_for_cabinet(cabinet)
    session = open_shopping_session(client, cabinet, str(user.id), headers)
    return cabinet, user, headers, session["id"]


def send(client, shopping, event_id, *, quantity=None, action="PICKUP", sku=PEPSI, group=None, items=None):
    cabinet, _, headers, session = shopping
    payload = _event_payload(cabinet, session, event_id)
    evidence = payload["payload_json"]
    evidence.update(action=action, sku_id=sku,
                    source_shelf="shelf_2" if action == "PICKUP" else None,
                    destination_shelf="shelf_2" if action == "RETURN" else None)
    if quantity is not None:
        evidence["quantity"] = quantity
    if group is not None:
        evidence["interaction_group_id"] = group
        evidence["evidence"] = {"interaction_group_id": group, "weight_event_id": f"weight-{group}",
                                "bundle_items": items, "actual_aggregate_delta_g": -525 if action == "PICKUP" else 525,
                                "expected_aggregate_weight_g": 525, "aggregate_tolerance_g": 32}
    return client.post("/api/v1/device-events", json=payload,
                       headers={**headers, "Idempotency-Key": f"request-{event_id}"})


@pytest.mark.parametrize("quantity,expected", [(None, 1), (1, 1), (2, 2), (4, 4)])
def test_product_event_quantity_default_and_multi_unit_are_backend_priced(client, shopping, db_session, quantity, expected):
    response = send(client, shopping, "pickup", quantity=quantity)
    assert response.status_code == 201, response.text
    db_session.expire_all()
    cart = db_session.query(SessionCart).one()
    assert cart.total_quantity == expected
    assert cart.items[0].quantity == expected
    assert int(cart.items[0].unit_price) == 12000
    assert int(cart.subtotal) == expected * 12000
    retry = send(client, shopping, "pickup", quantity=quantity)
    assert retry.status_code == 201, retry.text
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == expected


@pytest.mark.parametrize("quantity", [0, -1, 5, 1000000, True, False, 1.0, 2.5, "2"])
def test_invalid_quantity_cannot_create_cart_or_product_event(client, shopping, db_session, quantity):
    response = send(client, shopping, "invalid", quantity=quantity)
    assert response.status_code == 400, response.text
    assert db_session.query(SessionCart).count() == 0
    assert db_session.query(DeviceEvent).filter_by(event_type=DeviceEventType.PRODUCT_INTERACTION).count() == 0


def test_quantity_uses_configured_bounded_maximum(client, shopping, db_session, monkeypatch):
    monkeypatch.setattr(settings, "MAX_INTERACTION_BUNDLE_ITEMS", 2)
    assert send(client, shopping, "too-many", quantity=3).status_code == 400
    assert send(client, shopping, "allowed", quantity=2).status_code == 201
    assert db_session.query(SessionCart).one().total_quantity == 2


def test_return_quantity_and_underflow_are_safe(client, shopping, db_session):
    assert send(client, shopping, "pickup", quantity=2).status_code == 201
    failure = send(client, shopping, "underflow", quantity=3, action="RETURN")
    assert failure.status_code == 400, failure.text
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 2
    returned = send(client, shopping, "return", quantity=2, action="RETURN")
    assert returned.status_code == 201, returned.text
    assert send(client, shopping, "return", quantity=2, action="RETURN").status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 0


def test_multi_sku_bundle_persists_and_websocket_broadcasts_only_complete_cart(client, shopping, db_session):
    cabinet, user, _, session = shopping
    items = {MILO: 1, PEPSI: 1}
    with client.websocket_connect(f"/api/v1/ws/sessions/{session}/temp-cart") as websocket:
        websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
        assert websocket.receive_json()["type"] == "temp_cart.connected"
        for action, group, expected in [("PICKUP", "pickup-bundle", 2), ("RETURN", "return-bundle", 0)]:
            first = send(client, shopping, f"{group}-milo", sku=MILO, quantity=1, action=action, group=group, items=items)
            assert first.status_code == 201, first.text
            db_session.expire_all()
            cart = db_session.query(SessionCart).first()
            assert (cart.total_quantity if cart else 0) == (0 if action == "PICKUP" else 2)
            # A new request/service reconstructs pending children entirely from
            # persisted DeviceEvents; no in-memory bundle coordinator is needed.
            second = send(client, shopping, f"{group}-pepsi", sku=PEPSI, quantity=1, action=action, group=group, items=items)
            assert second.status_code == 201, second.text
            message = websocket.receive_json()
            assert message["type"] == "temp_cart.updated"
            assert message["data"]["total_quantity"] == expected
            assert message["data"]["subtotal"] == expected * 12000
            assert {item["sku"]: item["quantity"] for item in message["data"]["items"]} == (items if expected else {})
            db_session.expire_all()
            assert db_session.query(SessionCart).one().total_quantity == expected
    for sku in (MILO, PEPSI):
        assert send(client, shopping, f"pickup-bundle-{'milo' if sku == MILO else 'pepsi'}", sku=sku,
                    quantity=1, group="pickup-bundle", items=items).status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 0
    assert db_session.query(DeviceEvent).filter_by(event_type=DeviceEventType.PRODUCT_INTERACTION).count() == 4


def test_conflicting_or_duplicate_bundle_child_cannot_partially_apply(client, shopping, db_session):
    items = {MILO: 1, PEPSI: 1}
    assert send(client, shopping, "first", sku=MILO, quantity=1, group="bundle", items=items).status_code == 201
    assert send(client, shopping, "duplicate-sku", sku=MILO, quantity=1, group="bundle", items=items).status_code == 409
    assert send(client, shopping, "conflict", sku=PEPSI, quantity=2, group="bundle", items={MILO: 1, PEPSI: 2}).status_code == 400
    assert db_session.query(SessionCart).count() == 0
    assert send(client, shopping, "second", sku=PEPSI, quantity=1, group="bundle", items=items).status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().total_quantity == 2


def test_bundle_return_underflow_rolls_back_every_sku_mutation(client, shopping, db_session):
    assert send(client, shopping, "milo-pickup", sku=MILO, quantity=1).status_code == 201
    assert send(client, shopping, "pepsi-pickup", sku=PEPSI, quantity=1).status_code == 201
    items = {MILO: 1, PEPSI: 2}
    assert send(client, shopping, "milo-return", sku=MILO, quantity=1, action="RETURN", group="return", items=items).status_code == 201
    failure = send(client, shopping, "pepsi-return", sku=PEPSI, quantity=2, action="RETURN", group="return", items=items)
    assert failure.status_code == 400, failure.text
    db_session.expire_all()
    cart = db_session.query(SessionCart).one()
    assert {item.sku_snapshot: item.quantity for item in cart.items} == {MILO: 1, PEPSI: 1}


@pytest.mark.parametrize("items", [{MILO: 1, PEPSI: 4}, {MILO: 1, "unknown": 1}, {MILO: 1, PEPSI: True}])
def test_invalid_bundle_map_is_rejected_before_first_child_persists(client, shopping, db_session, items):
    response = send(client, shopping, "invalid-bundle", sku=MILO, quantity=1, group="bundle", items=items)
    assert response.status_code in {400, 404}, response.text
    assert db_session.query(SessionCart).count() == 0
    assert db_session.query(DeviceEvent).filter_by(event_type=DeviceEventType.PRODUCT_INTERACTION).count() == 0


def test_multi_item_finalization_preserves_quantities_prices_stock_and_order_idempotency(client, shopping, db_session):
    cabinet, _, headers, session = shopping
    items = {MILO: 1, PEPSI: 2}
    before = {row.sku: row.quantity for row in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)}
    assert send(client, shopping, "milo", sku=MILO, quantity=1, group="bundle", items=items).status_code == 201
    assert send(client, shopping, "pepsi", sku=PEPSI, quantity=2, group="bundle", items=items).status_code == 201
    send_device_event(client, str(cabinet.id), session, "door_closed", headers)
    send_device_event(client, str(cabinet.id), session, "cart_ready", headers)
    payload = [{"sku": sku, "quantity": quantity} for sku, quantity in items.items()]
    response = finalize_cart(client, session, headers, items=payload, key="bundle-finalize")
    assert response.status_code == 201, response.text
    duplicate = finalize_cart(client, session, headers, items=payload, key="bundle-finalize")
    assert duplicate.status_code == 201, duplicate.text
    assert duplicate.json()["order"]["id"] == response.json()["order"]["id"]
    db_session.expire_all()
    order = db_session.query(Order).one()
    assert {item.sku_snapshot: item.quantity for item in order.items} == items
    assert int(order.final_amount) == 36000
    after = {row.sku: row.quantity for row in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)}
    assert all(after[sku] == before[sku] - quantity for sku, quantity in items.items())
