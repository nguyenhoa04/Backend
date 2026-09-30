from uuid import uuid4

import pytest

from app.core.security import verify_password
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole, UserStatus


def managed_user_payload(**overrides) -> dict:
    payload = {
        "email": "operator@example.com",
        "full_name": "Demo Operator",
        "phone_number": "0909000001",
        "password": "StrongPass123",
        "role": "operator",
        "status": "active",
    }
    payload.update(overrides)
    return payload


def test_admin_can_create_and_read_staff_account(
    client,
    db_session,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)

    response = client.post(
        "/api/v1/admin/users",
        headers=headers,
        json=managed_user_payload(email="  STAFF@Example.com  "),
    )

    assert response.status_code == 201, response.text
    data = response.json()
    assert data["email"] == "staff@example.com"
    assert data["role"] == "operator"
    assert data["status"] == "active"
    assert "password" not in data
    stored = db_session.query(User).filter(User.email == "staff@example.com").one()
    assert stored.password_hash != "StrongPass123"
    assert verify_password("StrongPass123", stored.password_hash)

    detail = client.get(f"/api/v1/admin/users/{data['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["full_name"] == "Demo Operator"

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "staff@example.com", "password": "StrongPass123"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "operator"


def test_admin_user_list_has_real_total_and_supports_search_role_status_filters(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(
        email="main-admin@example.com",
        full_name="Main Admin",
        role=UserRole.ADMIN,
    )
    user_factory(
        email="customer-one@example.com",
        full_name="Nguyen Customer",
        role=UserRole.USER,
    )
    user_factory(
        email="operator-one@example.com",
        full_name="Nguyen Operator",
        role=UserRole.OPERATOR,
        status=UserStatus.BLOCKED,
    )
    headers = auth_headers_for_user(admin)

    page = client.get("/api/v1/admin/users?limit=1", headers=headers)
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert len(page.json()["items"]) == 1

    searched = client.get("/api/v1/admin/users?search=nguyen", headers=headers)
    assert searched.status_code == 200
    assert searched.json()["total"] == 2

    filtered = client.get(
        "/api/v1/admin/users?role=operator&status=blocked",
        headers=headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["email"] == "operator-one@example.com"


def test_admin_can_update_profile_role_and_status_and_block_takes_effect_immediately(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    target = user_factory(
        email="target@example.com",
        full_name="Target User",
        role=UserRole.USER,
    )
    target_headers = auth_headers_for_user(target)

    response = client.patch(
        f"/api/v1/admin/users/{target.id}",
        headers=auth_headers_for_user(admin),
        json={
            "full_name": "Target Operator",
            "phone_number": "0909111222",
            "role": "operator",
            "status": "blocked",
        },
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["full_name"] == "Target Operator"
    assert data["role"] == "operator"
    assert data["status"] == "blocked"

    me = client.get("/api/v1/auth/me", headers=target_headers)
    assert me.status_code == 403
    assert me.json()["detail"] == "User account is not active."


def test_admin_password_reset_revokes_refresh_tokens_and_changes_login(
    client,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    admin = user_factory(role=UserRole.ADMIN)
    register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "password-reset@example.com",
            "full_name": "Password Reset",
            "phone_number": "0909333444",
            "password": "OldPass123",
        },
    )
    assert register.status_code == 201
    user_id = register.json()["user"]["id"]
    refresh_token = register.json()["refresh_token"]

    reset = client.patch(
        f"/api/v1/admin/users/{user_id}",
        headers=auth_headers_for_user(admin),
        json={"new_password": "NewPass456"},
    )
    assert reset.status_code == 200
    db_session.expire_all()
    assert db_session.query(RefreshToken).filter(RefreshToken.revoked_at.is_not(None)).count() == 1

    old_refresh = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
    )
    assert old_refresh.status_code == 401
    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "password-reset@example.com", "password": "OldPass123"},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "password-reset@example.com", "password": "NewPass456"},
    )
    assert new_login.status_code == 200


def test_admin_cannot_remove_own_admin_role_or_disable_own_account(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)

    demote = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        headers=headers,
        json={"role": "operator"},
    )
    assert demote.status_code == 400
    assert demote.json()["detail"] == "You cannot remove your own admin role."

    block = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        headers=headers,
        json={"status": "blocked"},
    )
    assert block.status_code == 400
    assert block.json()["detail"] == "You cannot deactivate or block your own admin account."

    rename = client.patch(
        f"/api/v1/admin/users/{admin.id}",
        headers=headers,
        json={"full_name": "Renamed Admin"},
    )
    assert rename.status_code == 200
    assert rename.json()["full_name"] == "Renamed Admin"


def test_admin_user_management_rejects_duplicate_identity_and_missing_user(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    existing = user_factory(
        email="existing@example.com",
        phone_number="0909555666",
    )
    target = user_factory(email="other@example.com", phone_number="0909777888")
    headers = auth_headers_for_user(admin)

    duplicate_email = client.patch(
        f"/api/v1/admin/users/{target.id}",
        headers=headers,
        json={"email": existing.email.upper()},
    )
    assert duplicate_email.status_code == 409

    duplicate_phone = client.patch(
        f"/api/v1/admin/users/{target.id}",
        headers=headers,
        json={"phone_number": existing.phone_number},
    )
    assert duplicate_phone.status_code == 409

    missing = client.patch(
        f"/api/v1/admin/users/{uuid4()}",
        headers=headers,
        json={"full_name": "Missing User"},
    )
    assert missing.status_code == 404


@pytest.mark.parametrize("role", [UserRole.USER, UserRole.OPERATOR])
def test_non_admin_cannot_manage_users(
    client,
    user_factory,
    auth_headers_for_user,
    role,
):
    user = user_factory(role=role)
    headers = auth_headers_for_user(user)
    assert client.get("/api/v1/admin/users", headers=headers).status_code == 403
    assert (
        client.post(
            "/api/v1/admin/users",
            headers=headers,
            json=managed_user_payload(),
        ).status_code
        == 403
    )


def test_admin_user_management_requires_authentication(client):
    assert client.get("/api/v1/admin/users").status_code == 401
    assert client.post("/api/v1/admin/users", json=managed_user_payload()).status_code == 401


def test_admin_user_update_rejects_empty_payload(
    client,
    user_factory,
    auth_headers_for_user,
):
    admin = user_factory(role=UserRole.ADMIN)
    target = user_factory()
    response = client.patch(
        f"/api/v1/admin/users/{target.id}",
        headers=auth_headers_for_user(admin),
        json={},
    )
    assert response.status_code == 422
