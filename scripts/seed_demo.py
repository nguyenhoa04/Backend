from pathlib import Path
from decimal import Decimal
import argparse
import sys


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPOSITORY_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR if BACKEND_DIR.is_dir() else REPOSITORY_ROOT))

from app.core.demo_product_catalog import DEMO_PRODUCTS, RETIRED_PRODUCT_SKUS, demo_products_for_cabinet
from app.core.security import hash_secret
from app.core.config import settings
from app.db import base as _db_base  # noqa: F401
from app.db.session import SessionLocal
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.cabinet_inventory import CabinetInventory
from app.models.cabinet_shelf import CabinetShelf
from app.models.cabinet_slot import CabinetSlot
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.user import User, UserRole
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.product_repository import ProductRepository
from app.repositories.user_repository import UserRepository
from app.repositories.wallet_repository import WalletRepository
from app.services.user_service import UserService
from app.services.wallet_service import WalletService
from app.schemas.user import UserCreateRequest


def build_demo_device_code(cabinet_code: str) -> str:
    return f"PI-{cabinet_code}"


def build_demo_device_key(cabinet_code: str) -> str:
    return f"demo-key-{cabinet_code.lower()}"


def ensure_cabinet(cabinet_code: str, name: str) -> tuple[Cabinet, str]:
    db = SessionLocal()
    try:
        cabinet_repository = CabinetRepository(db)
        cabinet = cabinet_repository.get_by_code(cabinet_code)
        raw_device_key = build_demo_device_key(cabinet_code)
        device_code = build_demo_device_code(cabinet_code)
        if cabinet:
            if cabinet.device_code != device_code or not cabinet.device_api_key_hash:
                cabinet.device_code = device_code
                cabinet.device_api_key_hash = hash_secret(raw_device_key)
                cabinet_repository.update(cabinet)
                db.commit()
                db.refresh(cabinet)
            return cabinet, raw_device_key

        cabinet = Cabinet(
            cabinet_code=cabinet_code,
            name=name,
            device_code=device_code,
            device_api_key_hash=hash_secret(raw_device_key),
            status=CabinetStatus.ACTIVE,
        )
        cabinet_repository.create(cabinet)
        db.commit()
        db.refresh(cabinet)
        return cabinet, raw_device_key
    finally:
        db.close()


def ensure_demo_user(email: str, phone_number: str, password: str):
    db = SessionLocal()
    try:
        user_repository = UserRepository(db)
        wallet_repository = WalletRepository(db)
        existing_user = user_repository.get_by_email(email)
        if existing_user:
            existing_wallet = wallet_repository.get_by_user_id(existing_user.id)
            return existing_user, existing_wallet

        user_service = UserService(db)
        wallet_service = WalletService(db)

        user = user_service.create_user(
            UserCreateRequest(
                email=email,
                full_name="Demo User",
                phone_number=phone_number,
                password=password,
            )
        )
        wallet = wallet_service.create_wallet(user.id, currency=settings.DEFAULT_CURRENCY)
        wallet_service.topup_wallet(
            user.id,
            amount=Decimal("500000"),
            description="Demo seed top-up",
        )
        return user, wallet
    finally:
        db.close()


def ensure_admin_user(email: str, phone_number: str, password: str):
    db = SessionLocal()
    try:
        user_repository = UserRepository(db)
        wallet_repository = WalletRepository(db)
        existing_user = user_repository.get_by_email(email)
        if existing_user:
            existing_user.full_name = "Demo Admin"
            existing_user.phone_number = phone_number
            existing_user.password_hash = hash_secret(password)
            existing_user.role = UserRole.ADMIN
            db.add(existing_user)
            db.commit()
            db.refresh(existing_user)
            existing_wallet = wallet_repository.get_by_user_id(existing_user.id)
            return existing_user, existing_wallet

        user = User(
            email=email,
            full_name="Demo Admin",
            phone_number=phone_number,
            password_hash=hash_secret(password),
            role=UserRole.ADMIN,
        )
        user_repository.create(user)
        db.commit()
        db.refresh(user)
        return user, wallet_repository.get_by_user_id(user.id)
    finally:
        db.close()


def ensure_demo_inventory(cabinet_code: str) -> list[CabinetInventory]:
    """Explicitly refill the canonical two-shelf stock, only between sessions."""
    db = SessionLocal()
    try:
        cabinet_repository = CabinetRepository(db)
        product_repository = ProductRepository(db)
        cabinet = cabinet_repository.get_by_code(cabinet_code)
        if not cabinet:
            raise RuntimeError(f"Cabinet not found: {cabinet_code}")
        cabinet_products = demo_products_for_cabinet(cabinet_code)
        if db.query(ShoppingSession.id).filter(
            ShoppingSession.cabinet_id == cabinet.id,
            ShoppingSession.status.notin_([
                ShoppingSessionStatus.COMPLETED, ShoppingSessionStatus.CANCELLED,
                ShoppingSessionStatus.FAILED,
            ]),
        ).first():
            raise RuntimeError(f"Cannot refill/reconfigure {cabinet_code} during an active session")

        existing_items = {
            item.sku.strip().lower(): item
            for item in db.query(CabinetInventory)
            .filter(CabinetInventory.cabinet_id == cabinet.id)
            .all()
        }
        demo_skus = {product["sku"] for product in cabinet_products}
        demo_ai_classes = {product["ai_class"] for product in DEMO_PRODUCTS}
        for sku, item in existing_items.items():
            if sku not in demo_skus:
                if item.quantity:
                    db.add(InventoryMovement(
                        cabinet_id=cabinet.id, product_id=item.product_id,
                        movement_type="demo_reconfigure", quantity_delta=-item.quantity,
                        quantity_before=item.quantity, quantity_after=0,
                        reference_code="seed_demo", reason="Removed from installed demo layout.",
                    ))
                # Existing movement rows retain their product/session/order
                # references; SQLAlchemy nulls only their removed stock-row FK.
                db.delete(item)

        for retired_product in (
            db.query(Product).filter(Product.sku.in_(RETIRED_PRODUCT_SKUS)).all()
        ):
            retired_product.is_active = False
            if retired_product.ai_class in demo_ai_classes:
                retired_product.ai_class = None
            db.add(retired_product)

        seeded_items: list[CabinetInventory] = []
        seeded_products: dict[str, Product] = {}
        for product in cabinet_products:
            product_model = product_repository.get_by_sku(product["sku"])
            if product_model is None:
                product_model = Product(
                    sku=product["sku"],
                    name=product["name"],
                    ai_class=product["ai_class"],
                    unit=product["unit"],
                    unit_price=product["unit_price"],
                    unit_weight_grams=product["unit_weight_grams"],
                    weight_tolerance_grams=product["tolerance_grams"],
                    is_active=True,
                )
                product_repository.create(product_model)
            else:
                product_model.name = product["name"]
                product_model.ai_class = product["ai_class"]
                product_model.unit = product["unit"]
                product_model.unit_price = product["unit_price"]
                product_model.unit_weight_grams = product["unit_weight_grams"]
                product_model.weight_tolerance_grams = product["tolerance_grams"]
                product_model.is_active = True
                db.add(product_model)
            db.flush()
            seeded_products[product["sku"]] = product_model

            item = existing_items.get(product["sku"])
            is_new = item is None
            if item is None:
                item = CabinetInventory(
                    cabinet_id=cabinet.id,
                    product_id=product_model.id,
                    sku=product_model.sku,
                )
            quantity_before = item.quantity if not is_new else 0
            item.product_id = product_model.id
            item.product_name = product_model.name
            item.unit_price = product_model.unit_price
            item.unit_weight_grams = product_model.unit_weight_grams
            item.quantity = product["initial_quantity"]
            db.add(item)
            db.flush()
            if is_new or item.quantity != quantity_before:
                db.add(
                    InventoryMovement(
                        cabinet_id=cabinet.id,
                        cabinet_inventory_id=item.id,
                        product_id=product_model.id,
                        movement_type="opening_balance" if is_new else "demo_refill",
                        quantity_delta=item.quantity - quantity_before,
                        quantity_before=quantity_before,
                        quantity_after=item.quantity,
                        reference_code="seed_demo",
                        reason="Initial demo inventory." if is_new else "Explicit demo refill.",
                    )
                )
            seeded_items.append(item)

        shelves: dict[str, CabinetShelf] = {}
        for sort_order, shelf_code in enumerate(("shelf_1", "shelf_2"), start=1):
            shelf = (
                db.query(CabinetShelf)
                .filter(
                    CabinetShelf.cabinet_id == cabinet.id,
                    CabinetShelf.shelf_code == shelf_code,
                )
                .one_or_none()
            )
            if shelf is None:
                shelf = CabinetShelf(
                    cabinet_id=cabinet.id,
                    shelf_code=shelf_code,
                    name=f"Shelf {sort_order}",
                )
            shelf.sort_order = sort_order
            shelf.is_active = any(product["expected_shelf"] == shelf_code for product in cabinet_products)
            db.add(shelf)
            db.flush()
            shelves[shelf_code] = shelf

        configured_skus = {product["sku"] for product in cabinet_products}
        expected_shelf_by_sku = {
            product["sku"]: product["expected_shelf"] for product in cabinet_products
        }
        for shelf in shelves.values():
            for slot in list(shelf.slots):
                if slot.product is not None and (
                    slot.product.sku not in configured_skus
                    or expected_shelf_by_sku[slot.product.sku] != shelf.shelf_code
                ):
                    db.delete(slot)

        for product in cabinet_products:
            shelf = shelves[product["expected_shelf"]]
            slot_code = f"slot_{product['sku']}"
            slot = (
                db.query(CabinetSlot)
                .filter(
                    CabinetSlot.shelf_id == shelf.id,
                    CabinetSlot.slot_code == slot_code,
                )
                .one_or_none()
            )
            if slot is None:
                slot = CabinetSlot(shelf_id=shelf.id, slot_code=slot_code)
            slot.product_id = seeded_products[product["sku"]].id
            slot.sensor_channel = product["expected_shelf"]
            slot.capacity = product["initial_quantity"]
            slot.is_active = True
            db.add(slot)

        db.commit()
        for item in seeded_items:
            db.refresh(item)
        return seeded_items
    finally:
        db.close()


def remove_uninstalled_demo_stock(cabinet_code: str) -> list[str]:
    """Remove retired stock/slots only, never refill or recalibrate survivors.

    Preserve product/order/session/movement history. This explicit deployment
    step is never run at gateway startup or during a nonterminal session.
    """
    db = SessionLocal()
    try:
        cabinet = CabinetRepository(db).get_by_code(cabinet_code)
        if cabinet is None:
            raise RuntimeError(f"Cabinet not found: {cabinet_code}")
        if db.query(ShoppingSession.id).filter(
            ShoppingSession.cabinet_id == cabinet.id,
            ShoppingSession.status.notin_([
                ShoppingSessionStatus.COMPLETED, ShoppingSessionStatus.CANCELLED,
                ShoppingSessionStatus.FAILED,
            ]),
        ).first():
            raise RuntimeError(f"Cannot reconfigure {cabinet_code} during an active session")
        installed = {product["sku"] for product in demo_products_for_cabinet(cabinet_code)}
        removed = []
        for item in db.query(CabinetInventory).filter_by(cabinet_id=cabinet.id).all():
            if item.sku in installed:
                continue
            removed.append(item.sku)
            if item.quantity:
                db.add(InventoryMovement(
                    cabinet_id=cabinet.id, product_id=item.product_id,
                    movement_type="demo_reconfigure", quantity_delta=-item.quantity,
                    quantity_before=item.quantity, quantity_after=0,
                    reference_code="remove_uninstalled_demo_stock",
                    reason="Removed from installed demo layout; remaining stock unchanged.",
                ))
            db.delete(item)
        for slot in db.query(CabinetSlot).join(CabinetShelf).filter(
            CabinetShelf.cabinet_id == cabinet.id,
        ).all():
            if slot.product is not None and slot.product.sku not in installed:
                db.delete(slot)
        db.commit()
        return sorted(removed)
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo accounts or explicitly refill demo inventory.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--inventory-only", metavar="CABINET_CODE",
                        help="Refill/reconfigure only this cabinet; leave accounts and other stock unchanged")
    actions.add_argument("--remove-uninstalled", metavar="CABINET_CODE",
                        help="Remove retired stock/slots only; preserve remaining quantities/calibration")
    args = parser.parse_args()
    if args.remove_uninstalled:
        removed = remove_uninstalled_demo_stock(args.remove_uninstalled)
        print(f"Demo layout updated: {args.remove_uninstalled} removed={removed}; remaining stock unchanged")
        return
    if args.inventory_only:
        items = ensure_demo_inventory(args.inventory_only)
        print(f"Demo inventory updated: {args.inventory_only} "
              f"{ {item.sku: item.quantity for item in items} }")
        return
    cabinets = [
        ensure_cabinet("cabinet_001", "Mock Test Cabinet"),
        ensure_cabinet("CAB-DEMO-001", "Demo Cabinet 1"),
        ensure_cabinet("CAB-DEMO-002", "Demo Cabinet 2"),
    ]
    user, wallet = ensure_demo_user(
        email="demo.user@example.com",
        phone_number="0909999999",
        password="StrongPass123",
    )
    admin_user, _ = ensure_admin_user(
        email="admin@example.com",
        phone_number="0908888888",
        password="AdminPass123",
    )
    demo_inventory = {
        cabinet_code: ensure_demo_inventory(cabinet_code)
        for cabinet_code in ("CAB-DEMO-001", "CAB-DEMO-002")
    }

    print("Demo seed complete.")
    print(f"User ID: {user.id}")
    print(f"User Email: {user.email}")
    print(f"Wallet ID: {wallet.id if wallet else 'created and available'}")
    print(f"Admin User ID: {admin_user.id}")
    print(f"Admin Email: {admin_user.email}")
    print("Admin Password: AdminPass123")
    if settings.ALLOW_LEGACY_SHARED_DEVICE_KEY:
        print(f"Legacy shared device API key: {settings.PI_SHARED_API_KEY}")
    print("Demo product inventory:")
    for cabinet_code, items in demo_inventory.items():
        print(f"  {cabinet_code}:")
        for item in items:
            print(
                f"    - {item.sku}: {item.product_name}, "
                f"price={item.unit_price}, "
                f"unit_weight={item.unit_weight_grams}g, quantity={item.quantity}"
            )
    print("Cabinets:")
    for cabinet, raw_device_key in cabinets:
        print(f"  - {cabinet.cabinet_code}: {cabinet.name}")
        print(f"    device_code={cabinet.device_code}")
        print(f"    device_key={raw_device_key}")


if __name__ == "__main__":
    main()
