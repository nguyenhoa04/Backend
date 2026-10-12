from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token
from app.models.order import Order
from app.models.payment_attempt import PaymentAttempt
from app.models.session_cart import SessionCart
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.payment_service import PaymentService
from app.services.session_balance_service import SessionBalanceService
from app.services.session_lifecycle_service import SessionLifecycleService
from test_session_finalization import checkout_case
from test_wallet_balance_guard import copy_test_database


def set_balance(c, amount):
    c["wallet"].balance = Decimal(amount)
    c["db_session"].commit()


def auth(c):
    return {"Authorization": f"Bearer {create_access_token(str(c['user'].id))}"}


def connect(c):
    return c["client"].websocket_connect(f"/api/v1/ws/sessions/{c['session'].id}/temp-cart")


def authenticate(ws, c):
    ws.send_json({"type": "authenticate", "access_token": create_access_token(str(c["user"].id)),
                  "include_balance": True})
    assert ws.receive_json()["type"] == "temp_cart.connected"
    return receive_balance(ws)


def receive_balance(ws):
    while True:
        event = ws.receive_json()
        if event["type"] in {"session.balance", "session.balance.snapshot"}:
            return event["data"]


def topup(c, amount, key):
    return c["client"].post(f"/api/v1/wallets/users/{c['user'].id}/topup",
        headers={**auth(c), "Idempotency-Key": key}, json={"amount": str(amount)})


def test_confirmed_pickup_return_topup_and_reconnect_warnings(checkout_case):
    c = checkout_case
    set_balance(c, 50000)
    with connect(c) as ws:
        assert authenticate(ws, c)["insufficient_balance"] is False
        assert c["product"](1, "take-four", 4).status_code == 201
        first = receive_balance(ws)
        assert first["cart_total"] == "48000.00" and first["insufficient_balance"] is False
        assert c["product"](2, "take-one", 1).status_code == 201
        warning = receive_balance(ws)
        assert warning["wallet_balance"] == "50000.00"
        assert warning["cart_total"] == "60000.00"
        assert warning["shortfall_amount"] == "10000.00"
        assert warning["insufficient_balance"] is True
        returned = c["event"]("product_interaction", {"event_id": "return-one", "interaction_sequence": 3,
            "status": "CONFIRMED", "action": "RETURN", "sku_id": "milo_180ml", "quantity": 1}, "return-one")
        assert returned.status_code == 201, returned.text
        assert receive_balance(ws)["insufficient_balance"] is False
        assert c["product"](4, "take-again", 1).status_code == 201
        warning = receive_balance(ws)
        assert warning["insufficient_balance"] is True
        assert topup(c, 10000, "live-topup").status_code == 200
        cleared = receive_balance(ws)
        assert cleared["insufficient_balance"] is False
        assert Decimal(cleared["shortfall_amount"]) == 0
        assert cleared["wallet_balance"] == "60000.00"
        assert cleared["cart_version"] == warning["cart_version"]
        assert cleared["wallet_version"] == warning["wallet_version"] + 1
        assert topup(c, 10000, "live-topup").status_code == 200
    # New socket and fresh DB session reconstruct without the in-memory cart cache.
    with connect(c) as ws:
        assert authenticate(ws, c) == cleared
    with Session(c["db_session"].bind) as restarted:
        assert SessionBalanceService(restarted).get(c["session"].id).model_dump(mode="json") == cleared
    rest = c["client"].get(f"/api/v1/sessions/{c['session'].id}/balance", headers=auth(c))
    assert rest.json() == cleared
    c["db_session"].expire_all()
    assert c["db_session"].scalar(select(SessionCart)).cart_version == 4
    assert c["wallet"].balance == 60000


def test_unconfirmed_and_duplicate_interactions_do_not_change_balance_projection(checkout_case):
    c = checkout_case
    set_balance(c, 0)
    rejected = c["event"]("product_interaction", {"event_id": "uncertain", "interaction_sequence": 1,
        "status": "UNCERTAIN", "action": "PICKUP", "sku_id": "milo_180ml"}, "uncertain")
    assert rejected.status_code in {400, 422}
    assert SessionBalanceService(c["db_session"]).get(c["session"].id).cart_total == 0
    assert c["product"]().status_code == 201
    current = SessionBalanceService(c["db_session"]).get(c["session"].id)
    for _ in range(3):
        assert c["product"]().status_code == 201
    c["db_session"].expire_all()
    assert SessionBalanceService(c["db_session"]).get(c["session"].id) == current
    assert current.insufficient_balance is True and current.shortfall_amount == 12000


def prepare_unpaid(c):
    settings.AUTO_PAY_ON_FINALIZE = True
    set_balance(c, 100)
    assert c["product"]().status_code == 201
    c["close"]()
    receipt = c["final"]().json()
    assert receipt["ack_state"] == "PAYMENT_FAILED"
    assert receipt["order_id"] is not None
    db = c["db_session"]
    db.expire_all()
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert len(list(db.scalars(select(Order)))) == 1
    assert db.scalar(select(PaymentAttempt)).failure_code == "insufficient_balance"
    assert not list(db.scalars(select(WalletTransaction)))
    assert c["final"]().json() == receipt
    return UUID(receipt["order_id"])


def test_same_order_retry_after_topup_and_lost_response_recovery(checkout_case, tmp_path):
    from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
    from app.schemas.payment import PaymentRequest
    from app.services.idempotency_service import IdempotencyService
    c = checkout_case
    order_id = prepare_unpaid(c)
    assert topup(c, 20000, "retry-topup").status_code == 200
    # Simulate a Backend crash after the payment commit but before the HTTP
    # idempotency response is stored. A fresh Session recovers the same debit.
    path = f"/api/v1/payments/orders/{order_id}/pay"
    key = "lost-payment-response"
    db = c["db_session"]
    IdempotencyService(db).begin(key=key, method="POST", path=path,
        body=PaymentRequest(description="Retry existing order"))
    with Session(db.bind) as restarted:
        PaymentService(restarted).complete_wallet_payment(order_id, idempotency_key=key)
    db.expire_all()
    assert db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key)).status == IdempotencyKeyStatus.PROCESSING
    response = c["client"].post(path, headers={**auth(c), "Idempotency-Key": key},
                              json={"description": "Retry existing order"})
    assert response.status_code == 200, response.text
    assert response.json()["order"]["id"] == str(order_id)
    assert response.json()["wallet_balance_after"] == "8100.00"
    for _ in range(3):
        assert c["client"].post(path, headers={**auth(c), "Idempotency-Key": key},
            json={"description": "Retry existing order"}).json() == response.json()
    db.expire_all()
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))) == 1
    lifecycle = SessionLifecycleService(db).get(c["session"].id)
    assert lifecycle.status == "completed" and lifecycle.payment_status == "paid"
    assert lifecycle.failure_code is None
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.COMPLETED


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_retry_deducts_exactly_once_after_backend_restart(checkout_case, tmp_path, same_key):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.core.exceptions import ConflictError
    c = checkout_case
    order_id = prepare_unpaid(c)
    assert topup(c, 20000, "concurrent-topup").status_code == 200
    engine = copy_test_database(c["db_session"], tmp_path / "payments.db")
    barrier = Barrier(4)
    def run(index):
        with Session(engine) as db:
            barrier.wait()
            try:
                PaymentService(db).complete_wallet_payment(order_id,
                    idempotency_key="retry" if same_key else f"retry-{index}")
                return "paid"
            except ConflictError:
                db.rollback()
                return "already_paid"
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(4)))
        assert results.count("paid") == (4 if same_key else 1)
        with Session(engine) as db:
            assert db.get(Wallet, c["wallet"].id).balance == 8100
            assert len(list(db.scalars(select(Order)))) == 1
            assert len(list(db.scalars(select(WalletTransaction).where(
                WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))) == 1
            assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.COMPLETED
    finally:
        engine.dispose()


def test_review_required_existing_order_cannot_be_charged(checkout_case):
    from app.core.exceptions import ConflictError
    from app.models.session_finalization import SessionFinalization
    c = checkout_case
    order_id = prepare_unpaid(c)
    db = c["db_session"]
    db.get(SessionFinalization, c["session"].id).status = "REVIEW_REQUIRED"
    db.commit()
    assert topup(c, 20000, "review-topup").status_code == 200
    with pytest.raises(ConflictError, match="Unresolved physical events"):
        PaymentService(db).complete_wallet_payment(order_id, idempotency_key=str(uuid4()))
    db.rollback()
    assert db.get(Wallet, c["wallet"].id).balance == 20100
    assert not list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))



def test_concurrent_topups_do_not_lose_credits(checkout_case, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.services.wallet_service import WalletService
    c = checkout_case
    set_balance(c, 0)
    engine = copy_test_database(c["db_session"], tmp_path / "topups.db")
    barrier = Barrier(4)
    def run(index):
        with Session(engine) as db:
            barrier.wait()
            WalletService(db).topup_wallet(c["user"].id, Decimal(10000), idempotency_key=f"credit-{index}")
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run, range(4)))
        with Session(engine) as db:
            assert db.get(Wallet, c["wallet"].id).balance == 40000
            entries = list(db.scalars(select(WalletTransaction)))
            assert len(entries) == 4
            assert sorted(entry.balance_before for entry in entries) == [0, 10000, 20000, 30000]
            assert SessionBalanceService(db).get(c["session"].id).wallet_version == 4
    finally:
        engine.dispose()


def test_fractional_vnd_topup_is_rejected_without_ledger_write(checkout_case):
    c = checkout_case
    response = topup(c, "0.50", "fractional-vnd")
    assert response.status_code == 400
    c["db_session"].expire_all()
    assert c["wallet"].balance == 100000
    assert not list(c["db_session"].scalars(select(WalletTransaction)))


def test_balance_recovery_api_is_owner_scoped_and_missing_session_is_404(checkout_case, user_factory):
    c = checkout_case
    other = user_factory()
    path = f"/api/v1/sessions/{c['session'].id}/balance"
    assert c["client"].get(path).status_code == 401
    assert c["client"].get(path, headers={"Authorization": f"Bearer {create_access_token(str(other.id))}"}).status_code == 403
    assert c["client"].get(f"/api/v1/sessions/{uuid4()}/balance", headers=auth(c)).status_code == 404


def test_failure_after_wallet_flush_rolls_back_debit_but_retains_unpaid_order(checkout_case, monkeypatch):
    from app.core.exceptions import BusinessValidationError
    from app.services.wallet_service import WalletService
    c = checkout_case
    settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201
    c["close"]()
    original = WalletService.purchase_from_wallet
    def fail(self, **kwargs):
        original(self, **kwargs)
        raise BusinessValidationError("Validation failure after wallet flush")
    monkeypatch.setattr(WalletService, "purchase_from_wallet", fail)
    receipt = c["final"]().json()
    assert receipt["ack_state"] == "PAYMENT_FAILED" and receipt["order_id"] is not None
    db = c["db_session"]
    db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    assert not list(db.scalars(select(WalletTransaction)))
    assert db.scalar(select(Order)).payment_status.value == "unpaid"
    assert db.scalar(select(PaymentAttempt)).status.value == "failed"
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.PENDING_CHECKOUT
