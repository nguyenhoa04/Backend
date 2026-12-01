from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import create_access_token, hash_secret
from app.db.base import Base
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.user import User, UserRole, UserStatus
from main import app


TEST_DATABASE_URL = "sqlite://"

test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    future=True,
)
TestingSessionLocal = sessionmaker(bind=test_engine, class_=Session, autoflush=False, expire_on_commit=False)


def override_get_db() -> Generator[Session, None, None]:
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def setup_database() -> Generator[None, None, None]:
    previous_mock_topup = settings.MOCK_WALLET_TOPUP_ENABLED
    settings.MOCK_WALLET_TOPUP_ENABLED = True  # Explicitly enabled only for disposable legacy fixtures.
    previous_legacy_device_auth = settings.ALLOW_LEGACY_SHARED_DEVICE_KEY
    previous_auto_pay = settings.AUTO_PAY_ON_FINALIZE
    previous_minimum = settings.MIN_WALLET_BALANCE_TO_UNLOCK
    settings.AUTO_CREATE_TABLES = False
    settings.AUTO_PAY_ON_FINALIZE = False
    # Policy cases must not inherit an operator's local .env threshold. Tests
    # for another minimum explicitly override this stable baseline themselves.
    settings.MIN_WALLET_BALANCE_TO_UNLOCK = 50000
    # Older flow tests exercise the deprecated shared-key mode. Dedicated
    # authorization tests disable it and verify production behavior.
    settings.ALLOW_LEGACY_SHARED_DEVICE_KEY = True
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
    settings.MOCK_WALLET_TOPUP_ENABLED = previous_mock_topup
    settings.ALLOW_LEGACY_SHARED_DEVICE_KEY = previous_legacy_device_auth
    settings.AUTO_PAY_ON_FINALIZE = previous_auto_pay
    settings.MIN_WALLET_BALANCE_TO_UNLOCK = previous_minimum
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def device_headers() -> dict[str, str]:
    return {"X-Device-Key": settings.PI_SHARED_API_KEY}


def build_test_device_code(cabinet_code: str) -> str:
    return f"PI-{cabinet_code}"


def build_test_device_key(cabinet_code: str) -> str:
    return f"test-key-{cabinet_code.lower()}"


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def cabinet_factory(db_session: Session):
    def create_cabinet(
        cabinet_code: str | None = None,
        name: str = "Demo Cabinet",
        status: CabinetStatus = CabinetStatus.ACTIVE,
    ) -> Cabinet:
        resolved_cabinet_code = cabinet_code or f"CAB-{uuid4().hex[:6].upper()}"
        cabinet = Cabinet(
            cabinet_code=resolved_cabinet_code,
            name=name,
            device_code=build_test_device_code(resolved_cabinet_code),
            device_api_key_hash=hash_secret(build_test_device_key(resolved_cabinet_code)),
            status=status,
        )
        db_session.add(cabinet)
        db_session.commit()
        db_session.refresh(cabinet)
        return cabinet

    return create_cabinet


@pytest.fixture
def device_headers_for_cabinet():
    def build_headers(cabinet: Cabinet) -> dict[str, str]:
        return {
            "X-Device-Code": cabinet.device_code,
            "X-Device-Key": build_test_device_key(cabinet.cabinet_code),
        }

    return build_headers


@pytest.fixture
def user_factory(db_session: Session):
    def create_user(
        *,
        email: str | None = None,
        full_name: str = "Demo User",
        phone_number: str | None = None,
        role: UserRole = UserRole.CUSTOMER,
        status: UserStatus = UserStatus.ACTIVE,
    ) -> User:
        resolved_email = email or f"user-{uuid4().hex[:8]}@example.com"
        user = User(
            email=resolved_email,
            full_name=full_name,
            phone_number=phone_number,
            password_hash="test-password-hash",
            role=role,
            status=status,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return create_user


@pytest.fixture
def auth_headers_for_user():
    def build_headers(user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    return build_headers


@pytest.fixture
def funded_user_factory(user_factory, client):
    from wallet_test_helpers import fund_unlock
    def create_user(**kwargs):
        user = user_factory(**kwargs)
        fund_unlock(client, user.id)
        return user
    return create_user
