from decimal import Decimal
from uuid import uuid4

from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product
from app.models.user import UserRole


def build_refill_payload() -> dict:
    return {
        "items": [
            {
                "sku": "COKE-330",
                "product_name": "Coca Cola 330ml",
                "unit_price": "12000.00",
                "unit_weight_grams": 330.0,
                "quantity_added": 10,
            },
            {
                "sku": "WATER-500",
                "product_name": "Mineral Water 500ml",
                "unit_price": "8000.00",
                "unit_weight_grams": 500.0,
                "quantity_added": 5,
            },
        ],
        "note": "Weekly refill",
    }


def test_admin_can_get_cabinet_inventory(client, cabinet_factory, user_factory, auth_headers_for_user):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-001")
    admin_user = user_factory(role=UserRole.ADMIN, full_name="Inventory Admin")

    response = client.get(
        f"/api/v1/admin/cabinets/{cabinet.id}/inventory",
        headers=auth_headers_for_user(admin_user),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["cabinet_id"] == str(cabinet.id)
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert data["has_active_session"] is False
    assert data["items"] == []


def test_non_admin_cannot_access_refill_endpoint(client, cabinet_factory, user_factory, auth_headers_for_user):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-002")
    customer_user = user_factory(role=UserRole.CUSTOMER)

    response = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        json=build_refill_payload(),
        headers=auth_headers_for_user(customer_user),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin access is required."


def test_refill_success(client, cabinet_factory, user_factory, auth_headers_for_user):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-003")
    admin_user = user_factory(role=UserRole.ADMIN, full_name="Restock Admin")

    response = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        json=build_refill_payload(),
        headers=auth_headers_for_user(admin_user),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["cabinet_id"] == str(cabinet.id)
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert len(data["items"]) == 2
    assert data["items"][0]["quantity_added"] == 10


def test_refill_with_invalid_quantity_fails(client, cabinet_factory, user_factory, auth_headers_for_user):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-004")
    admin_user = user_factory(role=UserRole.ADMIN)

    response = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        json={
            "items": [
                {
                    "sku": "SNACK-001",
                    "product_name": "Snack",
                    "unit_price": "5000.00",
                    "unit_weight_grams": 50.0,
                    "quantity_added": 0,
                }
            ]
        },
        headers=auth_headers_for_user(admin_user),
    )

    assert response.status_code == 422


def test_refill_blocked_when_active_session_exists(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-005")
    admin_user = user_factory(role=UserRole.ADMIN)
    shopper = user_factory(email="shopper@example.com", phone_number="0901111222")

    active_session = ShoppingSession(
        session_code=f"SES-{uuid4().hex[:12].upper()}",
        user_id=shopper.id,
        cabinet_id=cabinet.id,
        status=ShoppingSessionStatus.AUTHORIZED,
    )
    db_session.add(active_session)
    db_session.commit()

    response = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        json=build_refill_payload(),
        headers=auth_headers_for_user(admin_user),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Cabinet cannot be refilled while an active shopping session exists."


def test_refill_creates_inventory_updates_and_log(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    cabinet = cabinet_factory(cabinet_code="CAB-INV-006")
    admin_user = user_factory(role=UserRole.ADMIN, full_name="Warehouse Admin")

    refill_response = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        json=build_refill_payload(),
        headers=auth_headers_for_user(admin_user),
    )
    assert refill_response.status_code == 200

    inventory_response = client.get(
        f"/api/v1/admin/cabinets/{cabinet.id}/inventory",
        headers=auth_headers_for_user(admin_user),
    )
    assert inventory_response.status_code == 200
    inventory_data = inventory_response.json()
    assert len(inventory_data["items"]) == 2
    coke_item = next(item for item in inventory_data["items"] if item["sku"] == "COKE-330")
    assert coke_item["product_name"] == "Coca Cola 330ml"
    assert Decimal(coke_item["unit_price"]) == Decimal("12000.00")
    assert coke_item["unit_weight_grams"] == 330.0
    assert coke_item["quantity"] == 10

    log_response = client.get(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill-logs",
        headers=auth_headers_for_user(admin_user),
    )
    assert log_response.status_code == 200
    log_data = log_response.json()
    assert log_data["total"] == 1
    assert log_data["items"][0]["admin_user_id"] == str(admin_user.id)
    assert log_data["items"][0]["admin_user_name"] == "Warehouse Admin"
    assert len(log_data["items"][0]["items"]) == 2

    product = db_session.query(Product).filter(Product.sku == "coke-330").one()
    assert product.name == "Coca Cola 330ml"
    assert product.unit == "box"

    movements = (
        db_session.query(InventoryMovement)
        .filter(
            InventoryMovement.cabinet_id == cabinet.id,
            InventoryMovement.actor_user_id == admin_user.id,
            InventoryMovement.movement_type == "refill",
        )
        .all()
    )
    assert sorted(movement.quantity_delta for movement in movements) == [5, 10]
    assert all(movement.actor_user_id == admin_user.id for movement in movements)
