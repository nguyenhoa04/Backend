from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.models.cabinet_inventory import CabinetInventory
from app.models.product import Product
from app.models.user import UserRole
from app.core.exceptions import BusinessValidationError
from app.schemas.session import FinalizeCartRequest
from app.services.cart_inventory_service import CartInventoryService


def product_payload(**overrides) -> dict:
    payload = {
        "sku": "banana",
        "name": "Chuối",
        "ai_class": "banana",
        "unit": "box",
        "unit_price": "25000.00",
        "unit_weight_grams": 600.0,
        "image_url": "https://example.com/banana.png",
        "is_active": True,
    }
    payload.update(overrides)
    return payload


def create_product(client, headers, **overrides) -> dict:
    response = client.post(
        "/api/v1/admin/products",
        headers=headers,
        json=product_payload(**overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_admin_can_create_get_list_search_and_filter_products(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    banana = create_product(client, headers)
    create_product(
        client,
        headers,
        sku="orange",
        name="Cam",
        ai_class="orange",
        is_active=False,
    )

    detail = client.get(f"/api/v1/admin/products/{banana['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["name"] == "Chuối"
    assert detail.json()["unit"] == "box"

    listed = client.get("/api/v1/admin/products?search=chu&is_active=true", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert [item["sku"] for item in listed.json()["items"]] == ["banana"]

    inactive = client.get("/api/v1/admin/products?is_active=false", headers=headers)
    assert inactive.status_code == 200
    assert inactive.json()["total"] == 1
    assert inactive.json()["items"][0]["sku"] == "orange"


@pytest.mark.parametrize("role", [UserRole.CUSTOMER, UserRole.OPERATOR])
def test_non_admin_cannot_read_or_write_product_management(
    client,
    user_factory,
    auth_headers_for_user,
    role,
):
    user = user_factory(role=role)
    headers = auth_headers_for_user(user)

    assert client.get("/api/v1/admin/products", headers=headers).status_code == 403
    assert (
        client.post("/api/v1/admin/products", headers=headers, json=product_payload()).status_code
        == 403
    )


def test_product_management_requires_authentication(client):
    assert client.get("/api/v1/admin/products").status_code == 401
    assert client.post("/api/v1/admin/products", json=product_payload()).status_code == 401


def test_duplicate_sku_and_ai_class_return_conflict(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    create_product(client, headers)

    duplicate_sku = client.post(
        "/api/v1/admin/products",
        headers=headers,
        json=product_payload(ai_class="second_banana"),
    )
    assert duplicate_sku.status_code == 409
    assert duplicate_sku.json()["detail"] == "A product with this SKU already exists."

    duplicate_ai = client.post(
        "/api/v1/admin/products",
        headers=headers,
        json=product_payload(sku="banana-premium"),
    )
    assert duplicate_ai.status_code == 409
    assert duplicate_ai.json()["detail"] == "A product with this AI class already exists."


def test_admin_update_syncs_current_inventory_but_preserves_quantity(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    product_data = create_product(client, headers)
    cabinet = cabinet_factory(cabinet_code="CAB-PRODUCT-001")
    product = db_session.get(Product, UUID(product_data["id"]))
    inventory = CabinetInventory(
        cabinet_id=cabinet.id,
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        unit_price=product.unit_price,
        unit_weight_grams=product.unit_weight_grams,
        quantity=7,
    )
    db_session.add(inventory)
    db_session.commit()

    response = client.patch(
        f"/api/v1/admin/products/{product.id}",
        headers=headers,
        json={
            "sku": "banana_box",
            "name": "Chuối hữu cơ",
            "unit_price": "30000.00",
            "unit_weight_grams": 650,
        },
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    updated_inventory = db_session.get(CabinetInventory, inventory.id)
    assert updated_inventory.sku == "banana_box"
    assert updated_inventory.product_name == "Chuối hữu cơ"
    assert updated_inventory.unit_price == Decimal("30000.00")
    assert updated_inventory.unit_weight_grams == 650
    assert updated_inventory.quantity == 7


def test_inactive_product_is_hidden_from_customer_catalog_but_visible_to_admin(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    admin = user_factory(role=UserRole.ADMIN)
    customer = user_factory(role=UserRole.CUSTOMER)
    admin_headers = auth_headers_for_user(admin)
    customer_headers = auth_headers_for_user(customer)
    product_data = create_product(client, admin_headers)
    product = db_session.get(Product, UUID(product_data["id"]))
    cabinet = cabinet_factory(cabinet_code="CAB-PRODUCT-002")
    db_session.add(
        CabinetInventory(
            cabinet_id=cabinet.id,
            product_id=product.id,
            sku=product.sku,
            product_name=product.name,
            unit_price=product.unit_price,
            unit_weight_grams=product.unit_weight_grams,
            quantity=7,
        )
    )
    db_session.commit()

    disabled = client.patch(
        f"/api/v1/admin/products/{product.id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False
    db_session.expire_all()

    customer_catalog = client.get(
        f"/api/v1/cabinets/code/{cabinet.cabinet_code}/inventory",
        headers=customer_headers,
    )
    assert customer_catalog.status_code == 200
    assert customer_catalog.json()["items"] == []

    admin_inventory = client.get(
        f"/api/v1/admin/cabinets/{cabinet.id}/inventory",
        headers=admin_headers,
    )
    assert admin_inventory.status_code == 200
    assert len(admin_inventory.json()["items"]) == 1

    with pytest.raises(BusinessValidationError, match="Product is inactive"):
        CartInventoryService(db_session).normalize_finalize_request(
            cabinet.id,
            FinalizeCartRequest(
                items=[
                    {
                        "sku": product.sku,
                        "name": product.name,
                        "quantity": 1,
                        "unit_price": product.unit_price,
                    }
                ]
            ),
        )


def test_patch_rejects_empty_payload_and_unknown_product(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    product = create_product(client, headers)

    empty = client.patch(f"/api/v1/admin/products/{product['id']}", headers=headers, json={})
    assert empty.status_code == 422

    missing = client.patch(
        f"/api/v1/admin/products/{uuid4()}",
        headers=headers,
        json={"name": "Không tồn tại"},
    )
    assert missing.status_code == 404


def test_refill_uses_product_management_as_catalog_source_of_truth(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    create_product(client, headers)
    cabinet = cabinet_factory(cabinet_code="CAB-PRODUCT-003")

    refill = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        headers=headers,
        json={
            "items": [
                {
                    "sku": "BANANA",
                    "product_name": "Untrusted refill name",
                    "unit_price": "1.00",
                    "unit_weight_grams": 1,
                    "quantity_added": 3,
                }
            ]
        },
    )

    assert refill.status_code == 200, refill.text
    item = refill.json()["items"][0]
    assert item["product_name"] == "Chuối"
    assert Decimal(item["unit_price"]) == Decimal("25000.00")
    assert item["unit_weight_grams"] == 600


def test_refill_rejects_inactive_catalog_product(
    client,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    product = create_product(client, headers, is_active=False)
    cabinet = cabinet_factory(cabinet_code="CAB-PRODUCT-004")

    refill = client.post(
        f"/api/v1/admin/cabinets/{cabinet.id}/refill",
        headers=headers,
        json={
            "items": [
                {
                    "sku": product["sku"],
                    "product_name": product["name"],
                    "unit_price": product["unit_price"],
                    "unit_weight_grams": product["unit_weight_grams"],
                    "quantity_added": 3,
                }
            ]
        },
    )

    assert refill.status_code == 409
    assert "Reactivate it in Product Management" in refill.json()["detail"]
