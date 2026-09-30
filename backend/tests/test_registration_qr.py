from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID

from app.models.cabinet import CabinetStatus
from app.models.registration_qr_token import RegistrationQrToken, RegistrationQrTokenStatus


def create_registration_qr(
    db_session,
    cabinet,
    *,
    token: str | None = None,
    status: RegistrationQrTokenStatus = RegistrationQrTokenStatus.ACTIVE,
    expires_at: datetime | None = None,
    max_uses: int | None = None,
    used_count: int = 0,
):
    registration_qr = RegistrationQrToken(
        cabinet_id=cabinet.id,
        token=token or token_urlsafe(24),
        status=status,
        expires_at=expires_at,
        max_uses=max_uses,
        used_count=used_count,
    )
    db_session.add(registration_qr)
    db_session.commit()
    db_session.refresh(registration_qr)
    return registration_qr


def test_validate_registration_qr_success(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-001")
    registration_qr = create_registration_qr(
        db_session,
        cabinet,
        token=token_urlsafe(24),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["can_register"] is True
    assert data["context"]["token"] == registration_qr.token
    assert data["context"]["cabinet_code"] == cabinet.cabinet_code
    assert data["context"]["cabinet_name"] == cabinet.name


def test_validate_registration_qr_not_found(client, cabinet_factory):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-002")

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": token_urlsafe(24), "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Registration QR not found."


def test_validate_registration_qr_expired(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-003")
    registration_qr = create_registration_qr(
        db_session,
        cabinet,
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
    )

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Registration QR has expired."

    db_session.refresh(registration_qr)
    assert registration_qr.status == RegistrationQrTokenStatus.EXPIRED


def test_validate_registration_qr_revoked(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-004")
    registration_qr = create_registration_qr(
        db_session,
        cabinet,
        status=RegistrationQrTokenStatus.REVOKED,
    )

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Registration QR has been revoked."


def test_validate_registration_qr_inactive_cabinet(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(
        cabinet_code="CAB-REG-005",
        status=CabinetStatus.INACTIVE,
    )
    registration_qr = create_registration_qr(db_session, cabinet)

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Cabinet is not available for registration."


def test_validate_registration_qr_cabinet_code_mismatch(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-006")
    registration_qr = create_registration_qr(db_session, cabinet)

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": "CAB-REG-999"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Registration QR does not belong to this cabinet."


def test_validate_registration_qr_max_uses_exceeded(client, cabinet_factory, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-REG-007")
    registration_qr = create_registration_qr(
        db_session,
        cabinet,
        max_uses=1,
        used_count=1,
    )

    response = client.post(
        "/api/v1/registration-qr/validate",
        json={"token": registration_qr.token, "cabinet_code": cabinet.cabinet_code},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Registration QR is no longer available."

