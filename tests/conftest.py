from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import hash_secret
from app.db.base import Base
from app.models.cabinet import Cabinet, CabinetStatus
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
    settings.AUTO_CREATE_TABLES = False
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    app.dependency_overrides[get_db] = override_get_db
    yield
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
