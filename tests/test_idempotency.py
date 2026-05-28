from decimal import Decimal

from app.core.security import create_access_token


def auth_headers(user_id: str, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def create_user(client):
    response = client.post(
        "/api/v1/users",
        json={
            "email": "idempotency-user@example.com",
            "full_name": "Idempotency User",
            "phone_number": "0912000001",
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_critical_mutation_requires_idempotency_key(client):
    user = create_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201

    response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "10000.00", "description": "Missing key"},
        headers=auth_headers(user["id"]),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Missing Idempotency-Key header."


def test_same_idempotency_key_and_same_body_replays_original_response(client):
    user = create_user(client)
    client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )

    headers = auth_headers(user["id"], "topup-replay-1")
    payload = {"amount": "15000.00", "description": "Replay safe top-up"}
    first_response = client.post(f"/api/v1/wallets/users/{user['id']}/topup", json=payload, headers=headers)
    second_response = client.post(f"/api/v1/wallets/users/{user['id']}/topup", json=payload, headers=headers)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json()["transaction"]["id"] == first_response.json()["transaction"]["id"]
    assert Decimal(second_response.json()["wallet"]["balance"]) == Decimal("15000.00")


def test_same_idempotency_key_and_different_body_conflicts(client):
    user = create_user(client)
    client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )

    headers = auth_headers(user["id"], "topup-body-conflict-1")
    first_response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "10000.00", "description": "Original"},
        headers=headers,
    )
    second_response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "20000.00", "description": "Different"},
        headers=headers,
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "Idempotency-Key was already used with a different request."
