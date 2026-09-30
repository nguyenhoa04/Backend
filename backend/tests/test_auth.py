from app.core.security import hash_token
from app.models.refresh_token import RefreshToken


def test_register_returns_jwt_token_pair_and_hashes_refresh_token(client, db_session):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "auth-register@example.com",
            "full_name": "Auth Register",
            "phone_number": "0911000001",
            "password": "StrongPass123",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["user"]["email"] == "auth-register@example.com"
    assert data["user"]["role"] == "user"

    stored_token = db_session.query(RefreshToken).one()
    assert stored_token.token_hash == hash_token(data["refresh_token"])
    assert stored_token.token_hash != data["refresh_token"]


def test_login_and_me_with_bearer_token(client):
    client.post(
        "/api/v1/users",
        json={
            "email": "auth-login@example.com",
            "full_name": "Auth Login",
            "phone_number": "0911000002",
            "password": "StrongPass123",
        },
    )

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "auth-login@example.com", "password": "StrongPass123"},
    )

    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    me_response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert me_response.status_code == 200
    assert me_response.json()["user"]["email"] == "auth-login@example.com"


def test_login_with_bad_password_fails(client):
    client.post(
        "/api/v1/users",
        json={
            "email": "auth-bad-password@example.com",
            "full_name": "Auth Bad Password",
            "phone_number": "0911000003",
            "password": "StrongPass123",
        },
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "auth-bad-password@example.com", "password": "WrongPass123"},
    )

    assert response.status_code == 401


def test_refresh_rotates_refresh_token(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "auth-refresh@example.com",
            "full_name": "Auth Refresh",
            "phone_number": "0911000004",
            "password": "StrongPass123",
        },
    )
    original_refresh_token = register_response.json()["refresh_token"]

    refresh_response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": original_refresh_token},
    )

    assert refresh_response.status_code == 200
    assert refresh_response.json()["refresh_token"] != original_refresh_token

    reused_response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": original_refresh_token},
    )

    assert reused_response.status_code == 401


def test_protected_endpoint_rejects_x_user_id_without_bearer_token(client, user_factory):
    user = user_factory()

    response = client.post(
        f"/api/v1/wallets/users/{user.id}",
        json={"currency": "VND"},
        headers={"X-User-Id": str(user.id)},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing bearer access token."
