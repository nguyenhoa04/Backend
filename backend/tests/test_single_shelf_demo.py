import importlib.util
from pathlib import Path
import sys

import pytest
from sqlalchemy.orm import Session

from app.core.demo_product_catalog import DEMO_PRODUCTS, demo_products_for_cabinet
from app.models.cabinet_inventory import CabinetInventory
from app.models.cabinet_shelf import CabinetShelf
from app.models.cabinet_slot import CabinetSlot
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from product_catalog import PRODUCT_CATALOG
from test_loadcell_flow import seed_demo_inventory


STOCK = {"milo_180ml": 2, "pepsi_can_330ml": 2, "pocky_strawberry_38g": 1,
         "nabati_cheese_50g": 1}
SHELF_ONE = {"milo_180ml", "pepsi_can_330ml"}
EXPECTED_SHELVES = {sku: "shelf_1" if sku in SHELF_ONE else "shelf_2" for sku in STOCK}


def seed_module(monkeypatch, db_session):
    spec = importlib.util.spec_from_file_location(
        "single_shelf_seed_demo", Path(__file__).parents[2] / "scripts" / "seed_demo.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "SessionLocal", lambda: Session(
        bind=db_session.get_bind(), autoflush=False, expire_on_commit=False,
    ))
    return module


def test_demo_seed_removes_stale_stock_and_moves_drink_slots_to_shelf_one(
    monkeypatch, db_session, cabinet_factory, client, device_headers_for_cabinet,
):
    cabinet = cabinet_factory("CAB-DEMO-001")
    other = cabinet_factory("CAB-DEMO-002")
    seed_demo_inventory(db_session, cabinet, quantity=7)
    for product in db_session.query(Product).all():
        db_session.add(CabinetInventory(
            cabinet_id=other.id, product_id=product.id, sku=product.sku,
            product_name=product.name, unit_price=product.unit_price,
            unit_weight_grams=product.unit_weight_grams, quantity=9,
        ))
    db_session.commit()
    old_inventory = db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id).all()
    old_ids = {item.sku: item.id for item in old_inventory}
    histories = []
    for item in old_inventory:
        movement = InventoryMovement(
            cabinet_id=cabinet.id, cabinet_inventory_id=item.id, product_id=item.product_id,
            movement_type="opening_balance", quantity_delta=7, quantity_before=0, quantity_after=7,
        )
        db_session.add(movement)
        histories.append(movement)
    for number, skus in [(1, ["th_true_milk_110ml", "pocky_strawberry_38g", "nabati_cheese_50g"]),
                         (2, list(SHELF_ONE))]:
        shelf = CabinetShelf(cabinet_id=cabinet.id, shelf_code=f"shelf_{number}", name=f"Shelf {number}")
        db_session.add(shelf)
        db_session.flush()
        for sku in skus:
            product = db_session.query(Product).filter_by(sku=sku).first()
            db_session.add(CabinetSlot(shelf_id=shelf.id, slot_code=f"slot_{sku}",
                                      product_id=product.id, capacity=7, sensor_channel=shelf.shelf_code))
    db_session.commit()
    history_ids = [movement.id for movement in histories]
    module = seed_module(monkeypatch, db_session)
    assert {item.sku: item.quantity for item in module.ensure_demo_inventory(cabinet.cabinet_code)} == STOCK
    db_session.expire_all()
    items = db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id).all()
    assert {item.sku: item.quantity for item in items} == STOCK
    assert all(item.id == old_ids[item.sku] for item in items)
    assert {item.sku: item.unit_weight_grams for item in items} == {
        sku: PRODUCT_CATALOG[sku]["unit_weight_grams"] for sku in STOCK
    }
    shelves = db_session.query(CabinetShelf).filter_by(cabinet_id=cabinet.id).all()
    assert {shelf.shelf_code for shelf in shelves if shelf.is_active} == {"shelf_1", "shelf_2"}
    assert {slot.product.sku for shelf in shelves for slot in shelf.slots} == set(STOCK)
    # Retiring cabinet stock does not delete the shared product or its history.
    assert db_session.query(Product).filter_by(sku="th_true_milk_110ml").one()
    removed = db_session.query(InventoryMovement).filter_by(
        cabinet_id=cabinet.id, movement_type="demo_reconfigure",
    ).one()
    assert removed.product.sku == "th_true_milk_110ml"
    assert removed.quantity_delta == -7 and removed.quantity_after == 0
    assert all(slot.sensor_channel == EXPECTED_SHELVES[slot.product.sku]
               and shelf.shelf_code == EXPECTED_SHELVES[slot.product.sku]
               and slot.capacity == STOCK[slot.product.sku]
               for shelf in shelves for slot in shelf.slots)
    assert db_session.query(InventoryMovement).filter(InventoryMovement.id.in_(history_ids)).count() == 5
    assert {item.quantity for item in db_session.query(CabinetInventory).filter_by(cabinet_id=other.id)} == {9}
    movements_before = db_session.query(InventoryMovement).count()
    module.ensure_demo_inventory(cabinet.cabinet_code)
    assert db_session.query(InventoryMovement).count() == movements_before  # Repeat seed is idempotent.
    response = client.get("/api/v1/device/inventory", headers=device_headers_for_cabinet(cabinet))
    assert response.status_code == 200, response.text
    assert {item["sku"]: item["quantity"] for item in response.json()["items"]} == STOCK


@pytest.mark.parametrize("status", [
    ShoppingSessionStatus.ACTIVE, ShoppingSessionStatus.CREATED,
    ShoppingSessionStatus.AUTHORIZED, ShoppingSessionStatus.UNLOCKED,
    ShoppingSessionStatus.SHOPPING, ShoppingSessionStatus.PENDING_CHECKOUT,
])
def test_demo_refill_does_not_overwrite_active_customer_stock(
    monkeypatch, db_session, cabinet_factory, user_factory, status,
):
    cabinet = cabinet_factory("CAB-DEMO-001")
    user = user_factory()
    seed_demo_inventory(db_session, cabinet, quantity=1)
    db_session.add(ShoppingSession(
        session_code="active-demo", cabinet_id=cabinet.id, user_id=user.id,
        status=status,
    ))
    db_session.commit()
    module = seed_module(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="during an active session"):
        module.ensure_demo_inventory(cabinet.cabinet_code)
    assert {item.quantity for item in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)} == {1}


def test_backend_demo_keeps_labels_but_installed_stock_has_only_four_skus():
    assert len(DEMO_PRODUCTS) == 5
    assert {item["sku"]: item["initial_quantity"]
            for item in demo_products_for_cabinet("CAB-DEMO-001")} == STOCK
    assert {item["sku"]: item["expected_shelf"] for item in demo_products_for_cabinet("CAB-DEMO-001")} == EXPECTED_SHELVES
    for item in DEMO_PRODUCTS:
        assert item["unit_weight_grams"] == PRODUCT_CATALOG[item["sku"]]["unit_weight_grams"]
        assert item["tolerance_grams"] == PRODUCT_CATALOG[item["sku"]]["tolerance_grams"]
    assert {item["sku"]: item["ai_class"] for item in DEMO_PRODUCTS} == {
        "milo_180ml": "milo", "pepsi_can_330ml": "pepsi",
        "pocky_strawberry_38g": "pocky", "nabati_cheese_50g": "nabati",
        "th_true_milk_110ml": "th_milk",
    }


def test_inventory_only_cli_prints_exact_cab_demo_stock(monkeypatch, db_session, cabinet_factory, capsys):
    cabinet = cabinet_factory("CAB-DEMO-001")
    module = seed_module(monkeypatch, db_session)
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--inventory-only", cabinet.cabinet_code])
    module.main()
    output = capsys.readouterr().out
    assert "Demo inventory updated: CAB-DEMO-001" in output
    for sku, quantity in STOCK.items():
        assert f"'{sku}': {quantity}" in output
    db_session.expire_all()
    assert {item.sku: item.quantity for item in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)} == STOCK


def test_remove_uninstalled_cli_preserves_current_stock_calibration_history_and_other_cabinets(
    monkeypatch, db_session, cabinet_factory, client, device_headers_for_cabinet, capsys,
):
    cabinet, other = cabinet_factory("CAB-DEMO-001"), cabinet_factory("CAB-DEMO-002")
    seed_demo_inventory(db_session, cabinet, quantity=3)  # Existing former five-SKU cabinet.
    th = db_session.query(Product).filter_by(sku="th_true_milk_110ml").one()
    nabati = db_session.query(Product).filter_by(sku="nabati_cheese_50g").one()
    nabati.unit_weight_grams = 64
    nabati.weight_tolerance_grams = 9
    db_session.add(CabinetInventory(cabinet_id=other.id, product_id=th.id, sku=th.sku,
        product_name=th.name, unit_price=th.unit_price, unit_weight_grams=113, quantity=4))
    shelf = CabinetShelf(cabinet_id=cabinet.id, shelf_code="shelf_2", name="Shelf 2")
    db_session.add(shelf)
    db_session.flush()
    for product in (th, nabati):
        db_session.add(CabinetSlot(shelf_id=shelf.id, product_id=product.id,
            slot_code=f"slot_{product.sku}", sensor_channel="shelf_2", capacity=3))
    th_stock = db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id, sku=th.sku).one()
    history = InventoryMovement(cabinet_id=cabinet.id, cabinet_inventory_id=th_stock.id,
        product_id=th.id, movement_type="opening_balance", quantity_delta=3,
        quantity_before=0, quantity_after=3)
    db_session.add(history)
    db_session.commit()
    history_id = history.id
    module = seed_module(monkeypatch, db_session)
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--remove-uninstalled", cabinet.cabinet_code])
    module.main()
    assert "removed=['th_true_milk_110ml']; remaining stock unchanged" in capsys.readouterr().out
    db_session.expire_all()
    assert {item.sku: item.quantity for item in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)} == {
        sku: 3 for sku in STOCK
    }
    assert db_session.query(CabinetInventory).filter_by(cabinet_id=other.id).one().quantity == 4
    assert db_session.query(CabinetSlot).filter_by(shelf_id=shelf.id).one().product.sku == nabati.sku
    assert (nabati.unit_weight_grams, nabati.weight_tolerance_grams) == (64, 9)
    assert db_session.get(InventoryMovement, history_id).product_id == th.id
    assert db_session.query(Product).filter_by(sku=th.sku).one().id == th.id
    assert db_session.query(InventoryMovement).filter_by(cabinet_id=cabinet.id, movement_type="demo_reconfigure").one().quantity_delta == -3
    count = db_session.query(InventoryMovement).count()
    assert module.remove_uninstalled_demo_stock(cabinet.cabinet_code) == []
    assert db_session.query(InventoryMovement).count() == count
    response = client.get("/api/v1/device/inventory", headers=device_headers_for_cabinet(cabinet))
    assert {item["sku"] for item in response.json()["items"]} == set(STOCK)


@pytest.mark.parametrize("status", [ShoppingSessionStatus.SHOPPING, ShoppingSessionStatus.PENDING_CHECKOUT])
def test_remove_uninstalled_does_not_change_stock_or_slots_during_session(
    monkeypatch, db_session, cabinet_factory, user_factory, status,
):
    cabinet, user = cabinet_factory(), user_factory()
    seed_demo_inventory(db_session, cabinet, quantity=2)
    db_session.add(ShoppingSession(session_code="remove-guard", cabinet_id=cabinet.id,
        user_id=user.id, status=status))
    db_session.commit()
    module = seed_module(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="during an active session"):
        module.remove_uninstalled_demo_stock(cabinet.cabinet_code)
    assert db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id).count() == 5
    assert {item.quantity for item in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id)} == {2}
