from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.security import create_access_token
from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.models.shopping_session import ShoppingSessionStatus


def create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Test User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, response.json()["id"])
    return response.json()


def generate_token(client, user_id: str, cabinet_code: str):
    response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
        headers={
            "Authorization": f"Bearer {create_access_token(user_id)}",
            "Idempotency-Key": f"qr-{user_id}-{cabinet_code}",
        },
    )
    return response


def generate_token_without_user_id(client, user_id: str, cabinet_code: str, key: str):
    return client.post(
        "/api/v1/qr-access/generate",
        json={"cabinet_code": cabinet_code},
        headers={
            "Authorization": f"Bearer {create_access_token(user_id)}",
            "Idempotency-Key": key,
        },
    )


def session_headers(base_headers: dict[str, str], token: str) -> dict[str, str]:
    return {**base_headers, "Idempotency-Key": f"session-{token}"}


def test_generate_qr_token_success(client, cabinet_factory):
    user = create_user(client, "qr-generate@example.com", "0903000001")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-001")

    response = generate_token(client, user["id"], cabinet.cabinet_code)

    assert response.status_code == 201
    data = response.json()
    assert data["user_id"] == user["id"]
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert data["status"] == "valid"
    assert data["used_at"] is None


def test_generate_qr_token_without_user_id_uses_authenticated_user(client, cabinet_factory):
    user = create_user(client, "qr-no-user-id@example.com", "0903000015")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-011")

    response = generate_token_without_user_id(client, user["id"], cabinet.cabinet_code, "qr-no-user-id")

    assert response.status_code == 201
    assert response.json()["user_id"] == user["id"]
    assert response.json()["cabinet_code"] == cabinet.cabinet_code


def test_generate_qr_token_with_matching_user_id_remains_supported(client, cabinet_factory):
    user = create_user(client, "qr-matching-user-id@example.com", "0903000016")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-012")

    response = generate_token(client, user["id"], cabinet.cabinet_code)

    assert response.status_code == 201
    assert response.json()["user_id"] == user["id"]


def test_generate_qr_token_rejects_spoofed_user_id(client, cabinet_factory):
    user = create_user(client, "qr-spoof-user@example.com", "0903000017")
    other_user = create_user(client, "qr-spoof-other@example.com", "0903000018")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-013")

    response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": other_user["id"], "cabinet_code": cabinet.cabinet_code},
        headers={
            "Authorization": f"Bearer {create_access_token(user['id'])}",
            "Idempotency-Key": "qr-spoofed-user-id",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "You can only generate QR tokens for yourself."


def test_validate_qr_token_success(client, cabinet_factory):
    user = create_user(client, "qr-validate@example.com", "0903000002")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-002")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/qr-access/validate",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["token_data"]["token"] == token_data["token"]
    assert data["token_data"]["status"] == "valid"


def test_expired_token_should_fail(client, cabinet_factory, db_session):
    user = create_user(client, "qr-expired@example.com", "0903000003")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-003")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    db_token = db_session.query(QrAccessToken).filter(QrAccessToken.id == UUID(token_data["id"])).one()
    db_token.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.add(db_token)
    db_session.commit()

    response = client.post(
        "/api/v1/qr-access/validate",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "QR token has expired."


def test_used_token_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "qr-used@example.com", "0903000004")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-004")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    assert session_response.status_code == 201

    response = client.post(
        "/api/v1/qr-access/validate",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "QR token has already been used."


def test_create_session_from_valid_qr_success(client, cabinet_factory, device_headers):
    user = create_user(client, "session-success@example.com", "0903000005")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-001")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["user_id"] == user["id"]
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert data["status"] == "authorized"
    assert data["session_code"].startswith("SES-")


def test_get_current_session_returns_own_active_session(client, cabinet_factory, device_headers):
    user = create_user(client, "session-current@example.com", "0903000019")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-011")
    token_data = generate_token(client, user["id"], cabinet.cabinet_code).json()
    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    assert session_response.status_code == 201

    response = client.get(
        "/api/v1/sessions/me/current",
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 200
    assert response.json()["session"]["id"] == session_response.json()["id"]
    assert response.json()["session"]["user_id"] == user["id"]


def test_get_current_session_excludes_completed_session(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "session-current-completed@example.com", "0903000020")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-012")
    token_data = generate_token(client, user["id"], cabinet.cabinet_code).json()
    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    assert session_response.status_code == 201
    db_session_obj = db_session.query(QrAccessToken).filter(QrAccessToken.token == token_data["token"]).one().shopping_session
    db_session_obj.status = ShoppingSessionStatus.COMPLETED
    db_session.add(db_session_obj)
    db_session.commit()

    response = client.get(
        "/api/v1/sessions/me/current",
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 200
    assert response.json() == {"session": None}


def test_get_current_session_does_not_return_another_users_session(client, cabinet_factory, device_headers):
    user = create_user(client, "session-current-owner@example.com", "0903000021")
    other_user = create_user(client, "session-current-other@example.com", "0903000022")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-013")
    token_data = generate_token(client, user["id"], cabinet.cabinet_code).json()
    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    assert session_response.status_code == 201

    response = client.get(
        "/api/v1/sessions/me/current",
        headers={"Authorization": f"Bearer {create_access_token(other_user['id'])}"},
    )

    assert response.status_code == 200
    assert response.json() == {"session": None}


def test_get_current_session_returns_null_when_user_has_no_session(client):
    user = create_user(client, "session-current-none@example.com", "0903000023")

    response = client.get(
        "/api/v1/sessions/me/current",
        headers={"Authorization": f"Bearer {create_access_token(user['id'])}"},
    )

    assert response.status_code == 200
    assert response.json() == {"session": None}


def test_create_session_with_device_bound_credentials_success(client, cabinet_factory, device_headers_for_cabinet):
    user = create_user(client, "session-device-bound@example.com", "0903000010")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-006")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers_for_cabinet(cabinet), token_data["token"]),
    )

    assert response.status_code == 201
    assert response.json()["cabinet_code"] == cabinet.cabinet_code


def test_create_session_retry_returns_existing_session(client, cabinet_factory, device_headers):
    user = create_user(client, "session-retry@example.com", "0903000011")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-007")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    first_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    second_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] == first_response.json()["id"]


def test_create_session_with_same_qr_without_idempotency_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "session-qr-reuse@example.com", "0903000012")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-008")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    first_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )
    second_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers={**device_headers, "Idempotency-Key": f"session-reuse-{token_data['token']}"},
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 400
    assert second_response.json()["detail"] == "QR token has already been used."


def test_create_session_from_expired_qr_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "session-expired-qr@example.com", "0903000013")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-009")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    db_token = db_session.query(QrAccessToken).filter(QrAccessToken.id == UUID(token_data["id"])).one()
    db_token.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.add(db_token)
    db_session.commit()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "QR token has expired."


def test_create_session_from_revoked_qr_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "session-revoked-qr@example.com", "0903000014")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-010")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    db_token = db_session.query(QrAccessToken).filter(QrAccessToken.id == UUID(token_data["id"])).one()
    db_token.status = QrAccessTokenStatus.REVOKED
    db_session.add(db_token)
    db_session.commit()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, token_data["token"]),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "QR token has been revoked."


def test_second_active_session_for_same_user_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "session-user-conflict@example.com", "0903000006")
    cabinet_one = cabinet_factory(cabinet_code="CAB-SES-002")
    cabinet_two = cabinet_factory(cabinet_code="CAB-SES-003")

    first_token = generate_token(client, user["id"], cabinet_one.cabinet_code).json()
    first_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": first_token["token"], "cabinet_code": cabinet_one.cabinet_code},
        headers=session_headers(device_headers, first_token["token"]),
    )
    assert first_session.status_code == 201

    second_token = generate_token(client, user["id"], cabinet_two.cabinet_code).json()
    second_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": second_token["token"], "cabinet_code": cabinet_two.cabinet_code},
        headers=session_headers(device_headers, second_token["token"]),
    )

    assert second_session.status_code == 409
    assert second_session.json()["detail"] == "User already has an active shopping session."


def test_second_active_session_for_same_cabinet_should_fail(client, cabinet_factory, device_headers):
    user_one = create_user(client, "session-cabinet-user1@example.com", "0903000007")
    user_two = create_user(client, "session-cabinet-user2@example.com", "0903000008")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-004")

    first_token = generate_token(client, user_one["id"], cabinet.cabinet_code).json()
    first_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": first_token["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, first_token["token"]),
    )
    assert first_session.status_code == 201

    second_token = generate_token(client, user_two["id"], cabinet.cabinet_code).json()
    second_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": second_token["token"], "cabinet_code": cabinet.cabinet_code},
        headers=session_headers(device_headers, second_token["token"]),
    )

    assert second_session.status_code == 409
    assert second_session.json()["detail"] == "Cabinet already has an active shopping session."

def test_create_session_without_device_key_should_fail(client, cabinet_factory):
    user = create_user(client, "session-auth@example.com", "0903000009")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-005")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers={"Idempotency-Key": f"session-{token_data['token']}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing X-Device-Key header."
