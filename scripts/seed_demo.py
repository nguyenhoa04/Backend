from decimal import Decimal

from app.core.security import hash_secret
from app.core.config import settings
from app.db import base as _db_base  # noqa: F401
from app.db.session import SessionLocal
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.cabinet_inventory import CabinetInventory
from app.models.user import User, UserRole
from app.repositories.cabinet_repository import CabinetRepository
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
        wallet_service.topup_wallet(user.id, amount=500000, description="Demo seed top-up")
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


def ensure_demo_inventory(cabinet_code: str) -> CabinetInventory:
    db = SessionLocal()
    try:
        cabinet_repository = CabinetRepository(db)
        cabinet = cabinet_repository.get_by_code(cabinet_code)
        if not cabinet:
            raise RuntimeError(f"Cabinet not found: {cabinet_code}")

        item = (
            db.query(CabinetInventory)
            .filter(
                CabinetInventory.cabinet_id == cabinet.id,
                CabinetInventory.sku == "OJ-330",
            )
            .one_or_none()
        )
        if not item:
            item = CabinetInventory(cabinet_id=cabinet.id, sku="OJ-330")

        item.product_name = "Orange Juice 330ml"
        item.unit_price = Decimal("15000.00")
        item.unit_weight_grams = 330.0
        item.quantity = 10
        db.add(item)
        db.commit()
        db.refresh(item)
        return item
    finally:
        db.close()


def main() -> None:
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
    demo_inventory_item = ensure_demo_inventory("CAB-DEMO-001")

    print("Demo seed complete.")
    print(f"User ID: {user.id}")
    print(f"User Email: {user.email}")
    print(f"Wallet ID: {wallet.id if wallet else 'created and available'}")
    print(f"Admin User ID: {admin_user.id}")
    print(f"Admin Email: {admin_user.email}")
    print("Admin Password: AdminPass123")
    print(f"Device API Key: {settings.PI_SHARED_API_KEY}")
    print(
        "Demo Inventory: "
        f"CAB-DEMO-001 {demo_inventory_item.sku} "
        f"{demo_inventory_item.product_name} "
        f"price={demo_inventory_item.unit_price} "
        f"unit_weight={demo_inventory_item.unit_weight_grams}g "
        f"quantity={demo_inventory_item.quantity}"
    )
    print("Cabinets:")
    for cabinet, raw_device_key in cabinets:
        print(f"  - {cabinet.cabinet_code}: {cabinet.name}")
        print(f"    device_code={cabinet.device_code}")
        print(f"    device_key={raw_device_key}")


if __name__ == "__main__":
    main()
