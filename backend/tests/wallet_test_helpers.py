"""Explicit funding for existing physical QR purchase-flow fixtures."""
from decimal import Decimal
from uuid import uuid4
from app.core.security import create_access_token


def fund_unlock(client, user_id):
    headers = {"Authorization": f"Bearer {create_access_token(str(user_id))}"}
    path = f"/api/v1/wallets/users/{user_id}"
    response = client.get(path, headers=headers)
    if response.status_code == 404:
        response = client.post(path, headers=headers, json={"currency": "VND"})
        assert response.status_code == 201
    else:
        assert response.status_code == 200
    amount = Decimal("50000") - Decimal(response.json()["balance"])
    if amount > 0:
        response = client.post(path + "/topup", json={"amount": str(amount)},
            headers={**headers, "Idempotency-Key": f"unlock-funding-{uuid4()}"})
        assert response.status_code == 200
