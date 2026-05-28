from decimal import Decimal
from uuid import UUID

from app.core.security import create_access_token
from app.models.user import UserRole
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.services.wallet_service import WalletService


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
    assert data["transaction"]["direction"] == "credit"
    assert data["transaction"]["user_id"] == user["id"]
    assert data["transaction"]["idempotency_key"] == f"topup-{user['id']}-50000"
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


def test_negative_topup_amount_should_fail(client):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201

    response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "-1000.00", "description": "Invalid"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-{user['id']}-negative"),
    )

    assert response.status_code == 422


def test_topup_idempotent_retry_does_not_duplicate_ledger_entry(client, db_session):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    assert wallet_response.status_code == 201
    wallet = wallet_response.json()

    headers = with_idempotency(auth_headers(user["id"]), "topup-ledger-idempotent-1")
    payload = {"amount": "25000.00", "description": "Idempotent top-up"}
    first_response = client.post(f"/api/v1/wallets/users/{user['id']}/topup", json=payload, headers=headers)
    second_response = client.post(f"/api/v1/wallets/users/{user['id']}/topup", json=payload, headers=headers)

    transactions = (
        db_session.query(WalletTransaction)
        .filter(WalletTransaction.wallet_id == UUID(wallet["id"]))
        .all()
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert first_response.json()["transaction"]["id"] == second_response.json()["transaction"]["id"]
    assert len(transactions) == 1
    assert transactions[0].direction.value == "credit"
    assert Decimal(transactions[0].balance_before) == Decimal("0.00")
    assert Decimal(transactions[0].balance_after) == Decimal("25000.00")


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
    assert data["items"][0]["direction"] == "credit"
    assert data["items"][0]["user_id"] == user["id"]
    assert Decimal(data["items"][0]["amount"]) == Decimal("50000.00")


def test_wallet_reconciliation_with_topup_has_no_mismatch(client, db_session):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    wallet = wallet_response.json()

    topup_response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "50000.00", "description": "Reconciliation top-up"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-reconcile-{user['id']}"),
    )

    result = WalletService(db_session).reconcile_wallet(UUID(wallet["id"]))

    assert topup_response.status_code == 200
    assert result.checked_wallets == 1
    assert result.mismatch_count == 0
    assert result.mismatches == []


def test_wallet_reconciliation_reports_corrupted_balance(client, db_session):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    wallet = wallet_response.json()
    topup_response = client.post(
        f"/api/v1/wallets/users/{user['id']}/topup",
        json={"amount": "50000.00", "description": "Before corruption"},
        headers=with_idempotency(auth_headers(user["id"]), f"topup-corrupt-{user['id']}"),
    )
    assert topup_response.status_code == 200

    db_wallet = db_session.query(Wallet).filter(Wallet.id == UUID(wallet["id"])).one()
    db_wallet.balance = Decimal("75000.00")
    db_session.add(db_wallet)
    db_session.commit()

    result = WalletService(db_session).reconcile_wallet(UUID(wallet["id"]))

    assert result.checked_wallets == 1
    assert result.mismatch_count == 1
    mismatch = result.mismatches[0]
    assert mismatch.wallet_id == UUID(wallet["id"])
    assert mismatch.user_id == UUID(user["id"])
    assert mismatch.wallet_balance == Decimal("75000.00")
    assert mismatch.ledger_balance_after == Decimal("50000.00")
    assert mismatch.difference == Decimal("25000.00")
    assert mismatch.latest_transaction_id is not None


def test_wallet_reconciliation_zero_wallet_without_transactions_has_no_mismatch(client, db_session):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    wallet = wallet_response.json()

    result = WalletService(db_session).reconcile_wallet(UUID(wallet["id"]))

    assert result.checked_wallets == 1
    assert result.mismatch_count == 0
    assert result.mismatches == []


def test_wallet_reconciliation_nonzero_wallet_without_transactions_is_mismatch(client, db_session):
    user = create_sample_user(client)
    wallet_response = client.post(
        f"/api/v1/wallets/users/{user['id']}",
        json={"currency": "VND"},
        headers=auth_headers(user["id"]),
    )
    wallet = wallet_response.json()

    db_wallet = db_session.query(Wallet).filter(Wallet.id == UUID(wallet["id"])).one()
    db_wallet.balance = Decimal("1000.00")
    db_session.add(db_wallet)
    db_session.commit()

    result = WalletService(db_session).reconcile_wallet(UUID(wallet["id"]))

    assert result.checked_wallets == 1
    assert result.mismatch_count == 1
    mismatch = result.mismatches[0]
    assert mismatch.wallet_balance == Decimal("1000.00")
    assert mismatch.ledger_balance_after == Decimal("0.00")
    assert mismatch.difference == Decimal("1000.00")
    assert mismatch.latest_transaction_id is None


def test_wallet_reconciliation_admin_endpoint(client, user_factory, auth_headers_for_user):
    admin = user_factory(email="wallet-admin@example.com", role=UserRole.ADMIN)
    response = client.get(
        "/api/v1/wallets/admin/reconciliation",
        headers=auth_headers_for_user(admin),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["checked_wallets"] == 0
    assert data["mismatch_count"] == 0
    assert data["mismatches"] == []


def test_wallet_reconciliation_endpoint_rejects_non_admin(client, user_factory, auth_headers_for_user):
    user = user_factory(email="wallet-non-admin@example.com", role=UserRole.USER)
    response = client.get(
        "/api/v1/wallets/admin/reconciliation",
        headers=auth_headers_for_user(user),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin access is required."
