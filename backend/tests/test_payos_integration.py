"""PayOS on the wallet/debt branch: mocked money, real auth and DB rules."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PayosNotConfiguredError
from app.core.exceptions import ConflictError
from app.models.debt import Debt
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.payos_payment import PayosPayment, PayosPaymentStatus
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession
from app.models.user import UserRole
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.services.payos_client import build_payos_client
from app.services.payos_service import PayosService
from app.services.payment_service import PaymentService
from app.services.wallet_service import WalletService
from app.services.session_lifecycle_service import SessionLifecycleService
from test_orders_payments import auth_headers
from test_payos_payments import payos_setup, _create_unpaid_order, _signed_webhook, _webhook_data
from test_partial_settlement import partial_case, auth, topup
from test_session_finalization import checkout_case
from test_wallet_balance_guard import copy_test_database


@pytest.fixture
def payos_case(client, cabinet_factory, device_headers, db_session, payos_setup):
    user, session, order = _create_unpaid_order(client, cabinet_factory, device_headers,
        "payos-integration@example.com", "0905000999", "CAB-PAYOS-INT")
    path = f"/api/v1/payments/orders/{order['id']}/payos"
    return SimpleNamespace(client=client, db=db_session, user=user, session=session,
                           order=order, path=path, sdk=payos_setup)


def link(c):
    response = c.client.post(c.path, json={})
    assert response.status_code == 200, response.text
    return response.json()["payment"]


def deliver(c, payment, **changes):
    data = {**_webhook_data(payment), **changes}
    return c.client.post("/api/v1/payments/payos/webhook",
        content=json.dumps(_signed_webhook(c.sdk.client, data)))


@pytest.mark.parametrize("method,suffix", [("POST", ""), ("GET", ""), ("POST", "/cancel")])
def test_payos_requires_owner_and_login(payos_case, user_factory, method, suffix):
    c = payos_case
    link(c)
    other = user_factory()
    kwargs = {"json": {}} if method == "POST" else {}
    for headers, expected in [({"Authorization": ""}, 401), (auth_headers(str(other.id)), 403)]:
        response = c.client.request(method, c.path + suffix, headers=headers, **kwargs)
        assert response.status_code == expected
    assert len(c.sdk.requests.created) == 1 and not c.sdk.requests.cancelled


def test_webhook_confirmation_is_admin_only(payos_case, user_factory, monkeypatch):
    c = payos_case
    path = "/api/v1/payments/payos/webhook/confirm"
    body = {"webhook_url": "https://example.com/payos/webhook"}
    assert c.client.post(path, json=body).status_code == 403
    admin = user_factory(role=UserRole.ADMIN)
    monkeypatch.setattr(c.sdk.client.webhooks, "confirm", lambda url, **kw: SimpleNamespace(
        webhook_url=url, account_name="TEST", account_number="TEST", name="TEST", short_name="TEST"))
    assert c.client.post(path, json=body, headers=auth_headers(str(admin.id))).status_code == 200


@pytest.mark.parametrize("option,value", [("PAYOS_ENABLED", False), ("ACADEMIC_DEMO_MODE", True),
    ("PAYOS_BASE_URL", "https://api-merchant.payos.vn")])
def test_disabled_or_nonlocal_demo_cannot_contact_provider(payos_case, monkeypatch, option, value):
    monkeypatch.setattr(settings, option, value)
    if option == "ACADEMIC_DEMO_MODE":
        monkeypatch.setattr(settings, "PAYOS_SANDBOX", False)
    with pytest.raises(PayosNotConfiguredError):
        build_payos_client()


@pytest.mark.parametrize("change", ["draft", "cancelled", "fraction", "currency", "review", "reset"])
def test_unsafe_order_never_creates_external_link(payos_case, change):
    c = payos_case
    order = c.db.get(Order, UUID(c.order["id"]))
    if change in {"draft", "cancelled"}:
        order.status = OrderStatus(change)
    elif change == "fraction":
        order.final_amount = Decimal("123.45")
    elif change == "currency":
        order.currency = "USD"
    else:
        session = c.db.get(ShoppingSession, order.session_id)
        if change == "review":
            session.checkout_state = "review_required"
        else:
            session.status = "reset_pending"
    c.db.commit()
    response = c.client.post(c.path, json={})
    assert response.status_code in {400, 409}, response.text
    assert not c.sdk.requests.created


@pytest.mark.parametrize("change", ["amount", "currency", "code", "link"])
def test_webhook_mismatch_does_not_settle_or_move_wallet(payos_case, change):
    c = payos_case
    payment = link(c)
    changes = {"amount": 1000} if change == "amount" else {
        "currency": "USD"} if change == "currency" else {"code": "01"} if change == "code" else {"paymentLinkId": "wrong-link"}
    assert deliver(c, payment, **changes).status_code == 200
    c.db.expire_all()
    assert c.db.get(Order, UUID(c.order["id"])).payment_status == OrderPaymentStatus.UNPAID
    assert not c.db.get(PayosPayment, UUID(payment["id"])).fulfilled
    assert not list(c.db.scalars(select(WalletTransaction).where(WalletTransaction.order_id == UUID(c.order["id"]))))


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b'{"data":{}}', b'\xff'])
def test_malformed_webhook_returns_400_without_changes(payos_case, body):
    c = payos_case
    link(c)
    assert c.client.post("/api/v1/payments/payos/webhook", content=body).status_code == 400
    c.db.expire_all()
    assert c.db.get(Order, UUID(c.order["id"])).payment_status == OrderPaymentStatus.UNPAID


def test_local_expiry_does_not_allow_an_unverified_wallet_charge(payos_case):
    c = payos_case
    payment = link(c)
    stored = c.db.get(PayosPayment, UUID(payment["id"]))
    stored.expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    c.db.commit()
    assert c.client.post(c.path, json={}).status_code == 409
    response = c.client.post(c.path.removesuffix("payos") + "pay", json={},
        headers={"Idempotency-Key": "expired-link-wallet"})
    assert response.status_code == 409
    assert len(c.sdk.requests.created) == 1


@pytest.mark.parametrize("paid_amount", [1000, 71000])
def test_polling_paid_with_wrong_received_amount_requires_review(payos_case, monkeypatch, paid_amount):
    c = payos_case
    payment = link(c)
    original = c.sdk.requests.get
    def wrong(*args, **kwargs):
        result = original(*args, **kwargs)
        return result.model_copy(update={"status": "PAID", "amount_paid": paid_amount})
    monkeypatch.setattr(c.sdk.client.payment_requests, "get", wrong)
    result = c.client.get(c.path)
    assert result.status_code == 200
    assert result.json()["status"] == "AMOUNT_MISMATCH" and not result.json()["fulfilled"]
    assert c.client.post(c.path, json={}).status_code == 409


def test_changed_remote_identity_is_rejected(payos_case, monkeypatch):
    c = payos_case
    link(c)
    original = c.sdk.requests.get
    monkeypatch.setattr(c.sdk.client.payment_requests, "get", lambda *a, **kw:
        original(*a, **kw).model_copy(update={"id": "different-link", "status": "PAID"}))
    assert c.client.get(c.path).status_code == 502


def test_provider_payment_after_review_stores_money_evidence_without_success(payos_case):
    c = payos_case
    payment = link(c)
    session = c.db.get(ShoppingSession, UUID(c.session["id"]))
    session.checkout_state = "review_required"
    c.db.commit()
    assert deliver(c, payment).status_code == 200
    c.db.expire_all()
    stored = c.db.get(PayosPayment, UUID(payment["id"]))
    assert stored.status == PayosPaymentStatus.PAID and not stored.fulfilled
    assert "Manual review" in stored.failure_reason
    assert c.db.get(Order, UUID(c.order["id"])).payment_status == OrderPaymentStatus.UNPAID


def test_debt_backed_orders_keep_topup_repayment_flow(partial_case, payos_setup):
    c = partial_case
    assert c["final"](c["partial_body"]).json()["ack_state"] == "COMPLETED"
    db = c["db_session"]
    order = db.scalar(select(Order))
    debt = db.scalar(select(Debt))
    original = debt.remaining_amount
    response = c["client"].post(f"/api/v1/payments/orders/{order.id}/payos", json={}, headers=auth(c, "payos-debt"))
    assert response.status_code == 409
    assert not payos_setup.requests.created
    assert topup(c, original).status_code == 200
    db.expire_all()
    assert debt.remaining_amount == 0 and order.payment_status == OrderPaymentStatus.PAID


def test_verified_checkout_receipts_realtime_and_duplicate_webhook(checkout_case, payos_setup):
    c = checkout_case
    assert c["product"]().status_code == 201
    c["close"]()
    initial = c["final"]().json()
    assert initial["ack_state"] == "PAYMENT_REQUIRED"
    db = c["db_session"]
    order = db.scalar(select(Order))
    saved = copy.deepcopy(db.get(SessionFinalization, c["session"].id).response_json)
    path = f"/api/v1/payments/orders/{order.id}/payos"
    client = c["client"]
    headers = auth_headers(str(c["user"].id))
    payment = client.post(path, json={}, headers=headers).json()["payment"]
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))
    with client.websocket_connect(f"/api/v1/ws/sessions/{c['session'].id}/temp-cart") as ws:
        ws.send_json({"type": "authenticate", "access_token": headers["Authorization"].split()[1], "include_lifecycle": True})
        assert ws.receive_json()["type"] == "temp_cart.connected"
        assert ws.receive_json()["type"] == "temp_cart.snapshot"
        first = ws.receive_json()["data"]
        assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
        event = ws.receive_json()["data"]
        assert event["status"] == "completed" and event["payment_method"] == "payos"
        assert event["external_paid"] == 12000 and event["charged"] == 0
        assert event["lifecycle_version"] > first["lifecycle_version"]
        assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
    ack = c["final"]().json()
    assert ack["ack_state"] == "COMPLETED" and ack["payment_method"] == "payos"
    assert ack["external_paid"] == ack["total"] == 12000
    db.expire_all()
    assert db.get(SessionFinalization, c["session"].id).response_json == saved
    assert db.get(Wallet, c["wallet"].id).balance == Decimal(100000)
    assert not list(db.scalars(select(WalletTransaction)))


def test_concurrent_link_creation_and_delivery_are_serialized(payos_case, tmp_path):
    c = payos_case
    path = tmp_path / "payos-race.db"
    engine = copy_test_database(c.db, path)
    def race(operation):
        barrier = Barrier(2)
        def run():
            barrier.wait(timeout=5)
            with Session(engine, expire_on_commit=False) as db:
                return operation(PayosService(db))
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(lambda _: run(), range(2)))
    try:
        results = race(lambda service: service.create_payment_link(UUID(c.order["id"]))[0].payos_order_code)
        assert results[0] == results[1] and len(c.sdk.requests.created) == 1
        with Session(engine) as db:
            payment = db.scalar(select(PayosPayment))
            data = _webhook_data({"payos_order_code": payment.payos_order_code, "amount": payment.amount,
                "description": payment.description, "account_number": payment.account_number,
                "payment_link_id": payment.payment_link_id})
        payload = json.dumps(_signed_webhook(c.sdk.client, data))
        assert all(r["success"] for r in race(lambda service: service.handle_webhook(payload)))
        with Session(engine) as db:
            assert db.scalar(select(PayosPayment)).fulfilled
            assert db.get(Order, UUID(c.order["id"])).payment_status == OrderPaymentStatus.PAID
            assert not list(db.scalars(select(WalletTransaction).where(WalletTransaction.order_id == UUID(c.order["id"]))))
    finally:
        engine.dispose()


def test_cancel_then_recreate_returns_the_new_link(payos_case):
    c = payos_case
    first = link(c)
    assert c.client.post(c.path + "/cancel", json={}).json()["payment"]["status"] == "CANCELLED"
    second = link(c)
    assert second["payos_order_code"] != first["payos_order_code"]
    assert link(c)["id"] == second["id"]
    assert c.client.get(c.path).json()["id"] == second["id"]
    assert len(c.sdk.requests.created) == 2


def test_cancelled_link_with_received_money_still_blocks_wallet(payos_case, monkeypatch):
    c = payos_case
    link(c)
    original = c.sdk.requests.get
    monkeypatch.setattr(c.sdk.client.payment_requests, "get", lambda *a, **kw:
        original(*a, **kw).model_copy(update={"status": "CANCELLED", "amount_paid": 1000}))
    response = c.client.get(c.path)
    assert response.json()["status"] == "AMOUNT_MISMATCH"
    assert c.client.post(c.path.removesuffix("payos") + "pay", json={},
        headers={"Idempotency-Key": "closed-money-wallet"}).status_code == 409


def test_stale_poll_or_failed_webhook_cannot_erase_received_money(payos_case):
    c = payos_case
    payment = link(c)
    c.db.get(ShoppingSession, UUID(c.session["id"])).checkout_state = "review_required"
    c.db.commit()
    assert deliver(c, payment).status_code == 200
    # Fake gateway still reports PENDING/0 after the signed PAID notification.
    result = c.client.get(c.path).json()
    assert result["status"] == "PAID" and result["paid_amount"] == payment["amount"]
    assert not result["fulfilled"]
    assert deliver(c, payment, code="01", amount=0).status_code == 200
    c.db.expire_all()
    stored = c.db.get(PayosPayment, UUID(payment["id"]))
    assert stored.status == PayosPaymentStatus.PAID and stored.paid_amount == payment["amount"]


def test_concurrent_wallet_and_payos_creation_cannot_both_win(payos_case, tmp_path):
    c = payos_case
    WalletService(c.db).topup_wallet(UUID(c.user["id"]), Decimal(50000), idempotency_key="race-fund")
    engine = copy_test_database(c.db, tmp_path / "wallet-payos-race.db")
    barrier = Barrier(2)
    def run(method):
        with Session(engine, expire_on_commit=False) as db:
            barrier.wait(timeout=5)
            try:
                if method == "payos":
                    PayosService(db).create_payment_link(UUID(c.order["id"]))
                else:
                    PaymentService(db).complete_wallet_payment(UUID(c.order["id"]), idempotency_key="race-purchase")
                return method
            except ConflictError:
                db.rollback()
                return None
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, ["payos", "wallet"]))
        assert len([r for r in results if r]) == 1
        with Session(engine) as db:
            wallet = db.scalar(select(Wallet).where(Wallet.user_id == UUID(c.user["id"])))
            captures = list(db.scalars(select(WalletTransaction).where(WalletTransaction.order_id == UUID(c.order["id"]))))
            if "wallet" in results:
                assert wallet.balance == 30000 and len(captures) == 1
                assert not list(db.scalars(select(PayosPayment)))
            else:
                assert wallet.balance == 100000 and not captures
                assert len(list(db.scalars(select(PayosPayment)))) == 1
    finally:
        engine.dispose()
