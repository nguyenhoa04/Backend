from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus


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
    return response.json()


def generate_token(client, user_id: str, cabinet_code: str):
    response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
    )
    return response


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


def test_validate_qr_token_success(client, cabinet_factory):
    user = create_user(client, "qr-validate@example.com", "0903000002")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-002")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/qr-access/validate",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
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
        headers=device_headers,
    )
    assert session_response.status_code == 201

    response = client.post(
        "/api/v1/qr-access/validate",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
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
        headers=device_headers,
    )

    assert response.status_code == 201
    data = response.json()
    assert data["user_id"] == user["id"]
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert data["status"] == "authorized"
    assert data["session_code"].startswith("SES-")


def test_create_session_with_device_bound_credentials_success(client, cabinet_factory, device_headers_for_cabinet):
    user = create_user(client, "session-device-bound@example.com", "0903000010")
    cabinet = cabinet_factory(cabinet_code="CAB-SES-006")
    token_response = generate_token(client, user["id"], cabinet.cabinet_code)
    token_data = token_response.json()

    response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=device_headers_for_cabinet(cabinet),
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
        headers=device_headers,
    )
    second_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token_data["token"], "cabinet_code": cabinet.cabinet_code},
        headers=device_headers,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] == first_response.json()["id"]


def test_second_active_session_for_same_user_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "session-user-conflict@example.com", "0903000006")
    cabinet_one = cabinet_factory(cabinet_code="CAB-SES-002")
    cabinet_two = cabinet_factory(cabinet_code="CAB-SES-003")

    first_token = generate_token(client, user["id"], cabinet_one.cabinet_code).json()
    first_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": first_token["token"], "cabinet_code": cabinet_one.cabinet_code},
        headers=device_headers,
    )
    assert first_session.status_code == 201

    second_token = generate_token(client, user["id"], cabinet_two.cabinet_code).json()
    second_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": second_token["token"], "cabinet_code": cabinet_two.cabinet_code},
        headers=device_headers,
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
        headers=device_headers,
    )
    assert first_session.status_code == 201

    second_token = generate_token(client, user_two["id"], cabinet.cabinet_code).json()
    second_session = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": second_token["token"], "cabinet_code": cabinet.cabinet_code},
        headers=device_headers,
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
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing X-Device-Key header."


def test_generating_again_revokes_the_previous_unused_token(client, cabinet_factory, device_headers):
    user = create_user(client, "qr-rotate@example.com", "0903000101")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-ROT")

    first = generate_token(client, user["id"], cabinet.cabinet_code)
    second = generate_token(client, user["id"], cabinet.cabinet_code)

    assert first.status_code == second.status_code == 201
    first_token, second_token = first.json()["token"], second.json()["token"]
    assert first_token != second_token
    assert client.get(f"/api/v1/qr-access/{first_token}").json()["status"] == "revoked"
    assert client.get(f"/api/v1/qr-access/{second_token}").json()["status"] == "valid"

    # The old QR can no longer open the cabinet; the newest one can.
    old_scan = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": first_token, "cabinet_code": cabinet.cabinet_code},
        headers=device_headers,
    )
    assert old_scan.status_code == 400
    assert "revoked" in old_scan.json()["detail"]
    new_scan = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": second_token, "cabinet_code": cabinet.cabinet_code},
        headers=device_headers,
    )
    assert new_scan.status_code == 201


def test_generating_again_marks_an_expired_leftover_as_expired(client, cabinet_factory, db_session):
    user = create_user(client, "qr-rotate-expired@example.com", "0903000102")
    cabinet = cabinet_factory(cabinet_code="CAB-QR-ROT2")
    first = generate_token(client, user["id"], cabinet.cabinet_code).json()

    token = db_session.get(QrAccessToken, UUID(first["id"]))
    token.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    assert generate_token(client, user["id"], cabinet.cabinet_code).status_code == 201
    db_session.expire_all()
    assert db_session.get(QrAccessToken, UUID(first["id"])).status == QrAccessTokenStatus.EXPIRED


def test_tokens_for_other_cabinets_are_not_revoked(client, cabinet_factory):
    user = create_user(client, "qr-rotate-other@example.com", "0903000103")
    cabinet_a = cabinet_factory(cabinet_code="CAB-QR-ROTA")
    cabinet_b = cabinet_factory(cabinet_code="CAB-QR-ROTB")

    token_a = generate_token(client, user["id"], cabinet_a.cabinet_code).json()["token"]
    generate_token(client, user["id"], cabinet_b.cabinet_code)

    assert client.get(f"/api/v1/qr-access/{token_a}").json()["status"] == "valid"
