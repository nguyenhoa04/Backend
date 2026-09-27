from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.cabinet_inventory import CabinetInventory
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product
from app.models.user import UserRole


def seed_movements(db_session, cabinet, actor):
    banana = Product(
        sku="banana",
        name="Chuối",
        ai_class="banana",
        unit="box",
        unit_price=Decimal("25000.00"),
        unit_weight_grams=600,
        is_active=True,
    )
    orange = Product(
        sku="orange",
        name="Cam",
        ai_class="orange",
        unit="box",
        unit_price=Decimal("30000.00"),
        unit_weight_grams=700,
        is_active=True,
    )
    db_session.add_all([banana, orange])
    db_session.flush()

    banana_inventory = CabinetInventory(
        cabinet_id=cabinet.id,
        product_id=banana.id,
        sku=banana.sku,
        product_name=banana.name,
        unit_price=banana.unit_price,
        unit_weight_grams=banana.unit_weight_grams,
        quantity=8,
    )
    orange_inventory = CabinetInventory(
        cabinet_id=cabinet.id,
        product_id=orange.id,
        sku=orange.sku,
        product_name=orange.name,
        unit_price=orange.unit_price,
        unit_weight_grams=orange.unit_weight_grams,
        quantity=4,
    )
    db_session.add_all([banana_inventory, orange_inventory])
    db_session.flush()

    movements = [
        InventoryMovement(
            cabinet_id=cabinet.id,
            cabinet_inventory_id=banana_inventory.id,
            product_id=banana.id,
            actor_user_id=actor.id,
            movement_type="opening_balance",
            quantity_delta=10,
            quantity_before=0,
            quantity_after=10,
            reference_code="SEED-001",
            reason="Initial demo stock",
        ),
        InventoryMovement(
            cabinet_id=cabinet.id,
            cabinet_inventory_id=orange_inventory.id,
            product_id=orange.id,
            actor_user_id=actor.id,
            movement_type="refill",
            quantity_delta=4,
            quantity_before=0,
            quantity_after=4,
            reference_code="REFILL-001",
            reason="Morning refill",
        ),
        InventoryMovement(
            cabinet_id=cabinet.id,
            cabinet_inventory_id=banana_inventory.id,
            product_id=banana.id,
            movement_type="sale",
            quantity_delta=-2,
            quantity_before=10,
            quantity_after=8,
            reference_code="ORD-001",
        ),
    ]
    db_session.add_all(movements)
    db_session.commit()
    return movements


def test_admin_can_list_search_filter_and_paginate_inventory_movements(
    client,
    db_session,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN, full_name="Inventory Auditor")
    cabinet = cabinet_factory(cabinet_code="CAB-MOV-001", name="Fruit Cabinet")
    seed_movements(db_session, cabinet, admin)
    headers = auth_headers_for_user(admin)

    listed = client.get(
        f"/api/v1/admin/inventory-movements?cabinet_id={cabinet.id}&limit=2",
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    data = listed.json()
    assert data["total"] == 3
    assert data["total_quantity_in"] == 14
    assert data["total_quantity_out"] == 2
    assert data["limit"] == 2
    assert len(data["items"]) == 2
    assert data["items"][0]["cabinet_code"] == "CAB-MOV-001"
    assert data["items"][0]["cabinet_name"] == "Fruit Cabinet"

    searched = client.get(
        "/api/v1/admin/inventory-movements?search=chuối",
        headers=headers,
    )
    assert searched.status_code == 200
    assert searched.json()["total"] == 2
    assert {item["product_sku"] for item in searched.json()["items"]} == {"banana"}

    sales = client.get(
        "/api/v1/admin/inventory-movements?movement_type=SALE",
        headers=headers,
    )
    assert sales.status_code == 200
    assert sales.json()["total"] == 1
    sale = sales.json()["items"][0]
    assert sale["quantity_delta"] == -2
    assert sale["quantity_before"] == 10
    assert sale["quantity_after"] == 8
    assert sale["reference_code"] == "ORD-001"


@pytest.mark.parametrize("role", [UserRole.CUSTOMER, UserRole.OPERATOR])
def test_non_admin_cannot_read_inventory_movements(
    client,
    user_factory,
    auth_headers_for_user,
    role,
):
    user = user_factory(role=role)
    response = client.get(
        "/api/v1/admin/inventory-movements",
        headers=auth_headers_for_user(user),
    )
    assert response.status_code == 403


def test_inventory_movements_require_authentication(client):
    response = client.get("/api/v1/admin/inventory-movements")
    assert response.status_code == 401


def test_inventory_movement_filters_validate_date_range_and_cabinet(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)

    invalid_range = client.get(
        "/api/v1/admin/inventory-movements"
        "?created_from=2026-09-16T12:00:00Z&created_to=2026-09-15T12:00:00Z",
        headers=headers,
    )
    assert invalid_range.status_code == 400
    assert "created_from" in invalid_range.json()["detail"]

    missing_cabinet = client.get(
        f"/api/v1/admin/inventory-movements?cabinet_id={uuid4()}",
        headers=headers,
    )
    assert missing_cabinet.status_code == 404
