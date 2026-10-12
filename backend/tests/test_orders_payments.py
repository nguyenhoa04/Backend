from decimal import Decimal
from uuid import UUID

from app.core.security import create_access_token
from app.models.order import Order, OrderStatus
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.user import UserRole
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.wallet_service import WalletService


def auth_headers(user_id: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
    if extra:
        headers.update(extra)
    return headers


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Order Payment User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_wallet(client, user_id: str, currency: str = "VND"):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}",
        json={"currency": currency},
        headers=auth_headers(user_id),
    )
    assert response.status_code == 201
    return response.json()


def topup_wallet(client, user_id: str, amount: str):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}/topup",
        json={"amount": amount, "description": "Test top-up"},
        headers=with_idempotency(auth_headers(user_id), f"topup-{user_id}-{amount}"),
    )
    assert response.status_code == 200
    return response.json()


def create_session(client, cabinet_code: str, user_id: str, device_headers: dict[str, str]):
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user_id)
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
        headers=with_idempotency(auth_headers(user_id), f"qr-{user_id}-{cabinet_code}"),
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]

    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet_code},
        headers=with_idempotency(device_headers, f"session-{token}"),
    )
    assert session_response.status_code == 201
    return session_response.json()


def create_order(
    client,
    session_id: str,
    user_id: str,
    *,
    discount_amount: str = "0.00",
    idempotency_key: str | None = None,
):
    response = client.post(
        "/api/v1/orders/from-session",
        json={
            "session_id": session_id,
            "discount_amount": discount_amount,
            "items": [
                {
                    "sku_snapshot": "SKU-001",
                    "product_name_snapshot": "Coke Zero",
                    "unit_price": "20000.00",
                    "quantity": 2,
                },
                {
                    "sku_snapshot": "SKU-002",
                    "product_name_snapshot": "Sandwich",
                    "unit_price": "30000.00",
                    "quantity": 1,
                },
            ],
        },
        headers=with_idempotency(auth_headers(user_id), idempotency_key or f"order-{session_id}"),
    )
    return response


def test_create_order_from_session_success(client, cabinet_factory, device_headers):
    user = create_user(client, "order-success@example.com", "0904000001")
    cabinet = cabinet_factory(cabinet_code="CAB-ORD-001")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)

    response = create_order(client, session["id"], user["id"])

    assert response.status_code == 201
    data = response.json()
    assert data["session_id"] == session["id"]
    assert data["status"] == "confirmed"
    assert data["payment_status"] == "unpaid"
    assert Decimal(data["subtotal_amount"]) == Decimal("70000.00")
    assert Decimal(data["final_amount"]) == Decimal("70000.00")
    assert len(data["items"]) == 2


def test_list_my_orders_returns_only_authenticated_user_orders(client, cabinet_factory, device_headers):
    first_user = create_user(client, "orders-me-first@example.com", "0904000013")
    second_user = create_user(client, "orders-me-second@example.com", "0904000014")
    first_cabinet = cabinet_factory(cabinet_code="CAB-ORD-ME-001")
    second_cabinet = cabinet_factory(cabinet_code="CAB-ORD-ME-002")
    first_session = create_session(client, first_cabinet.cabinet_code, first_user["id"], device_headers)
    second_session = create_session(client, second_cabinet.cabinet_code, second_user["id"], device_headers)
    first_order = create_order(client, first_session["id"], first_user["id"]).json()
    second_order = create_order(client, second_session["id"], second_user["id"]).json()

    response = client.get("/api/v1/orders/me", headers=auth_headers(first_user["id"]))

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == first_order["id"]
    assert data["items"][0]["id"] != second_order["id"]


def test_create_order_with_empty_cart_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "order-empty@example.com", "0904000002")
    cabinet = cabinet_factory(cabinet_code="CAB-ORD-002")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)

    response = client.post(
        "/api/v1/orders/from-session",
        json={"session_id": session["id"], "items": []},
        headers=with_idempotency(auth_headers(user["id"]), f"order-empty-{session['id']}"),
    )

    assert response.status_code == 422


def test_duplicate_order_for_same_session_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "order-duplicate@example.com", "0904000003")
    cabinet = cabinet_factory(cabinet_code="CAB-ORD-003")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)

    first_response = create_order(client, session["id"], user["id"])
    second_response = create_order(client, session["id"], user["id"], idempotency_key=f"order-duplicate-{session['id']}")

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "An order already exists for this shopping session."


def test_complete_payment_success(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "payment-success@example.com", "0904000004")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-001")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay order"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order['id']}"),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["order"]["payment_status"] == "paid"
    assert data["order"]["status"] == "completed"
    assert data["transaction"]["transaction_type"] == "purchase"
    assert data["transaction"]["direction"] == "debit"
    assert data["transaction"]["order_id"] == order["id"]
    assert data["transaction"]["session_id"] == session["id"]
    assert data["transaction"]["user_id"] == user["id"]
    assert Decimal(data["transaction"]["balance_before"]) == Decimal("100000.00")
    assert Decimal(data["transaction"]["balance_after"]) == Decimal("30000.00")
    assert Decimal(data["wallet_balance_after"]) == Decimal("30000.00")

    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    assert len(purchase_entries) == 1

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    assert session_response.json()["status"] == "completed"


def test_insufficient_balance_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "payment-insufficient@example.com", "0904000005")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-002")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "50000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay order"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order['id']}"),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Insufficient wallet balance."

    order_response = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers(user["id"]))
    assert order_response.status_code == 200
    assert order_response.json()["payment_status"] == "unpaid"

    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    assert purchase_entries == []

    attempts_response = client.get(
        f"/api/v1/payments/orders/{order['id']}/attempts",
        headers=auth_headers(user["id"]),
    )
    assert attempts_response.status_code == 200
    assert attempts_response.json()["total"] == 1
    assert attempts_response.json()["items"][0]["status"] == "failed"
    assert attempts_response.json()["items"][0]["failure_code"] == "insufficient_balance"


def test_paying_already_paid_order_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "payment-duplicate@example.com", "0904000006")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-003")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    first_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "First payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order['id']}"),
    )
    second_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Second payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-second-{order['id']}"),
    )

    assert first_payment.status_code == 200
    assert second_payment.status_code == 409
    assert second_payment.json()["detail"] == "Order has already been paid."


def test_paying_cancelled_order_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "payment-cancelled@example.com", "0904000011")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-005")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    db_order = db_session.query(Order).filter(Order.id == UUID(order["id"])).one()
    db_order.status = OrderStatus.CANCELLED
    db_session.add(db_order)
    db_session.commit()

    response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay cancelled order"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-cancelled-{order['id']}"),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Cancelled orders cannot be paid."


def test_insufficient_payment_can_be_retried_after_topup(
    client, cabinet_factory, device_headers, db_session
):
    user = create_user(client, "payment-failed-capture@example.com", "0904000012")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-006")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "50000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    failed_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Insufficient payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-failed-{order['id']}"),
    )
    topup_wallet(client, user["id"], "100000.00")
    replay_failed_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Insufficient payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-failed-{order['id']}"),
    )
    retry_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Retry after failed payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-after-failed-{order['id']}"),
    )

    assert failed_payment.status_code == 400
    assert replay_failed_payment.status_code == 400
    assert replay_failed_payment.json() == failed_payment.json()
    assert retry_payment.status_code == 200
    assert retry_payment.json()["order"]["payment_status"] == "paid"
    assert retry_payment.json()["order"]["status"] == "completed"

    attempts = (
        db_session.query(PaymentAttempt)
        .filter(PaymentAttempt.order_id == UUID(order["id"]))
        .order_by(PaymentAttempt.created_at)
        .all()
    )
    assert [attempt.status for attempt in attempts] == [
        PaymentAttemptStatus.FAILED,
        PaymentAttemptStatus.SUCCEEDED,
    ]
    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    assert len(purchase_entries) == 1


def test_refund_success(
    client, cabinet_factory, device_headers, db_session, user_factory, auth_headers_for_user
):
    user = create_user(client, "refund-success@example.com", "0904000007")
    cabinet = cabinet_factory(cabinet_code="CAB-REF-001")
    wallet = create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    payment_response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay before refund"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order['id']}"),
    )
    assert payment_response.status_code == 200
    admin = user_factory(role=UserRole.ADMIN)

    refund_response = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "Test refund"},
        headers=with_idempotency(auth_headers_for_user(admin), f"refund-{order['id']}"),
    )

    assert refund_response.status_code == 200
    data = refund_response.json()
    assert data["order"]["payment_status"] == "refunded"
    assert data["order"]["status"] == "cancelled"
    assert data["transaction"]["transaction_type"] == "refund"
    assert data["transaction"]["direction"] == "credit"
    assert data["transaction"]["order_id"] == order["id"]
    assert data["transaction"]["session_id"] == session["id"]
    assert data["transaction"]["user_id"] == user["id"]
    assert Decimal(data["transaction"]["balance_before"]) == Decimal("30000.00")
    assert Decimal(data["transaction"]["balance_after"]) == Decimal("100000.00")
    assert Decimal(data["wallet_balance_after"]) == Decimal("100000.00")

    refund_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.REFUND,
        )
        .all()
    )
    assert len(refund_entries) == 1

    reconciliation = WalletService(db_session).reconcile_wallet(UUID(wallet["id"]))
    assert reconciliation.checked_wallets == 1
    assert reconciliation.mismatch_count == 0
    assert reconciliation.mismatches == []


def test_refund_unpaid_order_should_fail(
    client, cabinet_factory, device_headers, user_factory, auth_headers_for_user
):
    user = create_user(client, "refund-unpaid@example.com", "0904000008")
    cabinet = cabinet_factory(cabinet_code="CAB-REF-002")
    create_wallet(client, user["id"])
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()
    admin = user_factory(role=UserRole.ADMIN)

    response = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "Refund unpaid"},
        headers=with_idempotency(auth_headers_for_user(admin), f"refund-{order['id']}"),
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot refund an unpaid order."


def test_payment_with_idempotency_key_returns_existing_transaction(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "payment-idempotent@example.com", "0904000009")
    cabinet = cabinet_factory(cabinet_code="CAB-PAY-004")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    first_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "First payment"},
        headers=with_idempotency(auth_headers(user["id"]), "pay-idempotent-1"),
    )
    second_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "First payment"},
        headers=with_idempotency(auth_headers(user["id"]), "pay-idempotent-1"),
    )

    assert first_payment.status_code == 200
    assert second_payment.status_code == 200
    assert second_payment.json()["transaction"]["id"] == first_payment.json()["transaction"]["id"]
    assert second_payment.json()["wallet_balance_after"] == first_payment.json()["wallet_balance_after"]

    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    assert len(purchase_entries) == 1


def test_refund_with_idempotency_key_returns_existing_transaction(
    client, cabinet_factory, device_headers, db_session, user_factory, auth_headers_for_user
):
    user = create_user(client, "refund-idempotent@example.com", "0904000010")
    cabinet = cabinet_factory(cabinet_code="CAB-REF-003")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    payment_response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay before refund"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order['id']}"),
    )
    assert payment_response.status_code == 200
    admin = user_factory(role=UserRole.ADMIN)

    first_refund = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "First refund"},
        headers=with_idempotency(auth_headers_for_user(admin), "refund-idempotent-1"),
    )
    second_refund = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "First refund"},
        headers=with_idempotency(auth_headers_for_user(admin), "refund-idempotent-1"),
    )

    assert first_refund.status_code == 200
    assert second_refund.status_code == 200
    assert second_refund.json()["transaction"]["id"] == first_refund.json()["transaction"]["id"]
    assert second_refund.json()["wallet_balance_after"] == first_refund.json()["wallet_balance_after"]

    refund_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order["id"]),
            WalletTransaction.transaction_type == WalletTransactionType.REFUND,
        )
        .all()
    )
    assert len(refund_entries) == 1


def test_refund_already_refunded_order_should_fail_with_new_key(
    client, cabinet_factory, device_headers, user_factory, auth_headers_for_user
):
    user = create_user(client, "refund-duplicate-new-key@example.com", "0904000013")
    cabinet = cabinet_factory(cabinet_code="CAB-REF-004")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order = create_order(client, session["id"], user["id"]).json()

    payment_response = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "Pay before duplicate refund"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-refund-duplicate-{order['id']}"),
    )
    admin = user_factory(role=UserRole.ADMIN)
    first_refund = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "First refund"},
        headers=with_idempotency(auth_headers_for_user(admin), f"refund-first-{order['id']}"),
    )
    second_refund = client.post(
        f"/api/v1/payments/orders/{order['id']}/refund",
        json={"reason": "Second refund"},
        headers=with_idempotency(auth_headers_for_user(admin), f"refund-second-{order['id']}"),
    )

    assert payment_response.status_code == 200
    assert first_refund.status_code == 200
    assert second_refund.status_code == 409
    assert second_refund.json()["detail"] == "Refund has already been processed for this order."
