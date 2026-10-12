from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from app.core.config import settings
from app.core.security import create_access_token
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.order_item import OrderItem
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import (
    WalletTransaction,
    WalletTransactionDirection,
    WalletTransactionType,
)


def auth_headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Finalize E2E User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_wallet(client, user_id: str):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}",
        json={"currency": "VND"},
        headers=auth_headers(user_id),
    )
    assert response.status_code == 201
    return response.json()


def topup_wallet(client, user_id: str, amount: str):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}/topup",
        json={"amount": amount, "description": "Finalize E2E top-up"},
        headers=with_idempotency(auth_headers(user_id), f"topup-finalize-e2e-{user_id}-{amount}"),
    )
    assert response.status_code == 200
    return response.json()


def create_session_from_qr(client, user_id: str, cabinet_code: str, device_headers: dict[str, str]):
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user_id)
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
        headers=with_idempotency(auth_headers(user_id), f"qr-finalize-e2e-{user_id}-{cabinet_code}"),
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]

    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet_code},
        headers=with_idempotency(device_headers, f"session-finalize-e2e-{token}"),
    )
    assert session_response.status_code == 201
    return session_response.json()


def create_device_event(
    client,
    *,
    cabinet_id: str,
    session_id: str,
    event_type: str,
    device_headers: dict[str, str],
) -> None:
    response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": cabinet_id,
            "session_id": session_id,
            "device_type": "raspberry_pi",
            "device_code": "PI-FINALIZE-E2E",
            "event_type": event_type,
            "correlation_id": f"finalize-e2e-{session_id}-{event_type}",
            "payload_json": {"event_type": event_type},
        },
        headers=with_idempotency(device_headers, f"event-finalize-e2e-{session_id}-{event_type}"),
    )
    assert response.status_code == 201


def prepare_ready_session(client, cabinet_factory, device_headers, *, email: str, phone: str):
    user = create_user(client, email, phone)
    cabinet = cabinet_factory()
    create_wallet(client, user["id"])
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    for event_type in ("unlock_sent", "door_opened", "door_closed", "cart_ready"):
        create_device_event(
            client,
            cabinet_id=str(cabinet.id),
            session_id=session["id"],
            event_type=event_type,
            device_headers=device_headers,
        )
    return user, cabinet, session


def finalize_payload(*, quantity: int = 2, unit_price: str = "25000.00") -> dict:
    return {
        "source": "raspberry_pi_gateway",
        "confidence": 0.97,
        "note": "correlation_id=test-finalize-e2e",
        "items": [
            {
                "sku": "SKU-100",
                "name": "Orange Juice",
                "unit_price": unit_price,
                "quantity": quantity,
            }
        ],
    }


def expected_snapshot_items(payload: dict) -> list[dict]:
    return [
        {
            "product_id": item.get("product_id"),
            "sku": item["sku"],
            "name": item["name"],
            "unit_price": item["unit_price"],
            "quantity": item["quantity"],
        }
        for item in payload["items"]
    ]


def finalize_cart(client, session_id: str, device_headers: dict[str, str], key: str, payload: dict | None = None):
    return client.post(
        f"/api/v1/sessions/{session_id}/finalize-cart",
        json=payload or finalize_payload(),
        headers=with_idempotency(device_headers, key),
    )


def pay_order(client, user_id: str, order_id: str, key: str):
    return client.post(
        f"/api/v1/payments/orders/{order_id}/pay",
        json={"description": "Finalize E2E wallet payment"},
        headers=with_idempotency(auth_headers(user_id), key),
    )


def test_finalize_cart_then_payment_happy_path_end_to_end(client, cabinet_factory, device_headers, db_session):
    user, _, session = prepare_ready_session(
        client,
        cabinet_factory,
        device_headers,
        email="finalize-e2e-happy@example.com",
        phone="0916000001",
    )
    topup_wallet(client, user["id"], "50000.00")

    finalize_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-happy")
    order = finalize_response.json()["order"]
    payment_response = pay_order(client, user["id"], order["id"], f"pay-finalize-e2e-{order['id']}")

    db_order = db_session.query(Order).filter(Order.id == UUID(order["id"])).one()
    order_items = db_session.query(OrderItem).filter(OrderItem.order_id == db_order.id).all()
    wallet = db_session.query(Wallet).filter(Wallet.user_id == UUID(user["id"])).one()
    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == db_order.id,
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )
    db_session_obj = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(session["id"])).one()

    assert finalize_response.status_code == 201
    assert payment_response.status_code == 200
    assert db_session_obj.status == ShoppingSessionStatus.COMPLETED
    assert db_order.status == OrderStatus.COMPLETED
    assert db_order.payment_status == OrderPaymentStatus.PAID
    assert Decimal(db_order.final_amount) == Decimal("50000.00")
    assert len(order_items) == 1
    assert order_items[0].sku_snapshot == "SKU-100"
    assert Decimal(order_items[0].line_total) == Decimal("50000.00")
    assert Decimal(wallet.balance) == Decimal("50000.00")
    assert len(purchase_entries) == 1
    assert purchase_entries[0].direction == WalletTransactionDirection.DEBIT
    assert Decimal(purchase_entries[0].balance_before) == Decimal("100000.00")
    assert Decimal(purchase_entries[0].balance_after) == Decimal("50000.00")
    assert purchase_entries[0].session_id == UUID(session["id"])
    assert len(snapshots) == 1
    assert snapshots[0].source == "raspberry_pi_gateway"
    assert snapshots[0].items_json == expected_snapshot_items(finalize_payload())


def test_finalize_cart_auto_pays_when_demo_flag_enabled(
    client,
    cabinet_factory,
    device_headers,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", True)
    user, _, session = prepare_ready_session(
        client,
        cabinet_factory,
        device_headers,
        email="finalize-e2e-auto-pay@example.com",
        phone="0916000021",
    )
    topup_wallet(client, user["id"], "50000.00")

    finalize_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-auto-pay")
    order = finalize_response.json()["order"]

    db_order = db_session.query(Order).filter(Order.id == UUID(order["id"])).one()
    wallet = db_session.query(Wallet).filter(Wallet.user_id == UUID(user["id"])).one()
    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == db_order.id,
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    db_session_obj = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(session["id"])).one()

    assert finalize_response.status_code == 201
    assert db_session_obj.status == ShoppingSessionStatus.COMPLETED
    assert db_order.status == OrderStatus.COMPLETED
    assert db_order.payment_status == OrderPaymentStatus.PAID
    assert Decimal(wallet.balance) == Decimal("50000.00")
    assert len(purchase_entries) == 1


def test_finalize_cart_idempotent_retry_does_not_duplicate_side_effects(client, cabinet_factory, device_headers, db_session):
    user, _, session = prepare_ready_session(
        client,
        cabinet_factory,
        device_headers,
        email="finalize-e2e-idempotent@example.com",
        phone="0916000002",
    )
    topup_wallet(client, user["id"], "50000.00")

    first_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-idempotent")
    second_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-idempotent")
    order_id = first_response.json()["order"]["id"]
    first_payment = pay_order(client, user["id"], order_id, f"pay-finalize-e2e-{order_id}")
    second_payment = pay_order(client, user["id"], order_id, f"pay-finalize-e2e-{order_id}")

    orders = db_session.query(Order).filter(Order.session_id == UUID(session["id"])).all()
    order_items = db_session.query(OrderItem).filter(OrderItem.order_id == UUID(order_id)).all()
    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order_id),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )
    wallet = db_session.query(Wallet).filter(Wallet.user_id == UUID(user["id"])).one()

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["order"]["id"] == order_id
    assert first_payment.status_code == 200
    assert second_payment.status_code == 200
    assert second_payment.json()["transaction"]["id"] == first_payment.json()["transaction"]["id"]
    assert len(orders) == 1
    assert len(order_items) == 1
    assert len(purchase_entries) == 1
    assert len(snapshots) == 1
    assert Decimal(wallet.balance) == Decimal("50000.00")


def test_finalize_cart_same_idempotency_key_with_different_cart_conflicts_without_extra_side_effects(
    client,
    cabinet_factory,
    device_headers,
    db_session,
):
    _, _, session = prepare_ready_session(
        client,
        cabinet_factory,
        device_headers,
        email="finalize-e2e-conflict@example.com",
        phone="0916000003",
    )

    first_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-conflict")
    conflict_response = finalize_cart(
        client,
        session["id"],
        device_headers,
        "finalize-e2e-conflict",
        payload=finalize_payload(quantity=1),
    )

    orders = db_session.query(Order).filter(Order.session_id == UUID(session["id"])).all()
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )

    assert first_response.status_code == 201
    assert conflict_response.status_code == 409
    assert conflict_response.json()["detail"] == "Idempotency-Key was already used with a different request."
    assert len(orders) == 1
    assert len(snapshots) == 1


def test_finalize_payment_with_insufficient_balance_has_no_purchase_ledger(
    client,
    cabinet_factory,
    device_headers,
    db_session,
    monkeypatch,
):
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", True)
    user, _, session = prepare_ready_session(
        client,
        cabinet_factory,
        device_headers,
        email="finalize-e2e-insufficient@example.com",
        phone="0916000004",
    )

    finalize_response = finalize_cart(client, session["id"], device_headers, "finalize-e2e-insufficient", payload=finalize_payload(quantity=3))
    order_id = finalize_response.json()["order"]["id"]
    wallet = db_session.query(Wallet).filter(Wallet.user_id == UUID(user["id"])).one()
    order = db_session.query(Order).filter(Order.id == UUID(order_id)).one()
    session_obj = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(session["id"])).one()
    purchase_entries = (
        db_session.query(WalletTransaction)
        .filter(
            WalletTransaction.order_id == UUID(order_id),
            WalletTransaction.transaction_type == WalletTransactionType.PURCHASE,
        )
        .all()
    )

    assert finalize_response.status_code == 201
    assert Decimal(wallet.balance) == Decimal("50000.00")
    assert purchase_entries == []
    assert order.status == OrderStatus.CONFIRMED
    assert order.payment_status == OrderPaymentStatus.UNPAID
    assert session_obj.status == ShoppingSessionStatus.PENDING_CHECKOUT

    attempts = db_session.query(PaymentAttempt).filter(PaymentAttempt.order_id == order.id).all()
    assert len(attempts) == 1
    assert attempts[0].status == PaymentAttemptStatus.FAILED
    assert attempts[0].failure_code == "insufficient_balance"

    topup_wallet(client, user["id"], "100000.00")
    retry_response = pay_order(client, user["id"], order_id, f"retry-finalize-e2e-{order_id}")
    assert retry_response.status_code == 200
    assert retry_response.json()["order"]["payment_status"] == "paid"
