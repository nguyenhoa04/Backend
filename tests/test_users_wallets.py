from decimal import Decimal

from app.core.security import create_access_token


def auth_headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_sample_user(client):
    response = client.post(
        "/api/v1/users",
        json={
            "email": "alice@example.com",
            "full_name": "Alice Nguyen",
            "phone_number": "0901000001",
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_user_success(client):
    response = client.post(
        "/api/v1/users",
        json={
            "email": "john@example.com",
            "full_name": "John Doe",
            "phone_number": "0901000000",
            "password": "StrongPass123",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "john@example.com"
    assert data["full_name"] == "John Doe"
    assert data["role"] == "user"
    assert data["status"] == "active"
    assert "id" in data


def test_duplicate_user(client):
    payload = {
        "email": "dup@example.com",
        "full_name": "Duplicate User",
        "phone_number": "0901222333",
        "password": "StrongPass123",
    }

    first_response = client.post("/api/v1/users", json=payload)
    second_response = client.post("/api/v1/users", json=payload)

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "A user with this email already exists."


def test_create_wallet_success(client):
    user = create_sample_user(client)

    response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["user_id"] == user["id"]
    assert Decimal(data["balance"]) == Decimal("0.00")
    assert data["currency"] == "VND"
    assert data["is_active"] is True


def test_topup_wallet_success(client):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201

    response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "50000.00", "description": "Demo top-up"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-{user['id']}-50000"),
    )

    assert response.status_code == 200
    data = response.json()
    assert Decimal(data["wallet"]["balance"]) == Decimal("50000.00")
    assert data["transaction"]["transaction_type"] == "topup"
    assert data["transaction"]["status"] == "completed"
    assert Decimal(data["transaction"]["amount"]) == Decimal("50000.00")
    assert Decimal(data["transaction"]["balance_before"]) == Decimal("0.00")
    assert Decimal(data["transaction"]["balance_after"]) == Decimal("50000.00")


def test_invalid_topup_amount(client):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201

    response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "0", "description": "Invalid"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-{user['id']}-invalid"),
    )

    assert response.status_code == 422


def test_list_wallet_transactions_success(client):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201
    wallet = wallet_response.json()

    topup_response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "50000.00", "description": "Demo top-up"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-{user['id']}-50000"),
    )
    assert topup_response.status_code == 200

    response = client.get(
        f"/api/v1/wallets/{wallet['id']}/transactions",
        params={"offset": 0, "limit": 50},
        headers=auth_headers(user["id"]),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["limit"] == 50
    assert data["offset"] == 0
    assert len(data["items"]) == 1
    assert data["items"][0]["transaction_type"] == "topup"
    assert Decimal(data["items"][0]["amount"]) == Decimal("50000.00")
