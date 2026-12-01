"""Verified finalization, debt integration and failure isolation."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
import os
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError
from app.core.security import create_access_token
from app.models.cabinet_inventory import CabinetInventory
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.payment_attempt import PaymentAttempt
from app.models.session_cart import SessionCart
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.session_finalization import SessionFinalRequest
from app.services.order_service import OrderService
from app.services.debt_service import DebtService
from app.services.payment_service import PaymentService
from app.services.session_cart_service import SessionCartService
from app.services.session_finalization_service import SessionFinalizationService
from app.services.session_settlement_service import SessionSettlementService
from app.services.wallet_service import WalletService
from app.db.base import Base
from test_session_finalization import checkout_case
from test_wallet_balance_guard import copy_test_database


@pytest.fixture
def partial_case(checkout_case, monkeypatch):
    c = checkout_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", True)
    # Task 4 makes consent a purchase precondition whenever settlement is enabled.
    from terms_fixtures import accept_test_terms
    accept_test_terms(c["db_session"], c["user"].id)
    c["wallet"].balance = Decimal(50000)
    c["db_session"].commit()
    assert c["product"](quantity=4).status_code == 201
    assert c["product"](2, "interaction-2", quantity=1).status_code == 201
    c["close"]()
    c["partial_body"] = c["body"](["interaction-1", "interaction-2"], version=2, quantity=5)
    return c


def auth(c, key):
    return {"Authorization": f"Bearer {create_access_token(str(c['user'].id))}", "Idempotency-Key": key}


def topup(c, amount, key="debt-topup"):
    return c["client"].post(f"/api/v1/wallets/users/{c['user'].id}/topup", headers=auth(c, key), json={"amount": str(amount)})


def assert_settlement(db, session_id, balance, charged, remaining):
    db.expire_all()
    order = db.scalars(select(Order).where(Order.session_id == session_id)).one()
    wallet = db.get(Wallet, order.wallet_id)
    assert order.final_amount == 60000 and wallet.balance == balance
    assert order.payment_status == (OrderPaymentStatus.PAID if not remaining else
        OrderPaymentStatus.PARTIALLY_PAID if charged else OrderPaymentStatus.UNPAID)
    assert order.status == (OrderStatus.COMPLETED if not remaining else OrderStatus.CONFIRMED)
    session = db.get(ShoppingSession, session_id)
    assert session.status == ShoppingSessionStatus.COMPLETED
    debt = db.scalar(select(Debt).where(Debt.order_id == order.id))
    if remaining:
        assert debt and debt.original_amount == debt.remaining_amount == remaining and debt.status == DebtStatus.OPEN
        assert debt.user_id == order.user_id and debt.session_id == session_id
    else:
        assert debt is None
    purchases = list(db.scalars(select(WalletTransaction).where(WalletTransaction.order_id == order.id)))
    assert len(purchases) == (1 if charged else 0)
    if charged:
        assert purchases[0].amount == charged and purchases[0].transaction_type == WalletTransactionType.PURCHASE
        assert purchases[0].balance_after == balance
        assert WalletService(db).reconcile_wallet(wallet.id).mismatch_count == 0
    attempts = list(db.scalars(select(PaymentAttempt).where(PaymentAttempt.order_id == order.id)))
    assert len(attempts) == (1 if charged else 0)
    if charged:
        assert attempts[0].amount == charged and attempts[0].status.value == "succeeded"
    movements = list(db.scalars(select(InventoryMovement).where(InventoryMovement.order_id == order.id)))
    assert len(movements) == 1 and movements[0].quantity_delta == -5
    assert db.get(CabinetInventory, movements[0].cabinet_inventory_id).quantity == 5
    assert db.scalar(select(SessionCart).where(SessionCart.session_id == session_id)).status == "finalized"
    return order


@pytest.mark.parametrize("initial,charged,remaining,balance", [(50000, 50000, 10000, 0), (100000, 60000, 0, 40000), (0, 0, 60000, 0)])
def test_full_partial_and_zero_wallet_settlement(partial_case, monkeypatch, initial, charged, remaining, balance):
    c = partial_case
    c["wallet"].balance = Decimal(initial)
    c["db_session"].commit()
    commits = []
    original = Session.commit
    def commit(db):
        commits.append(1)
        return original(db)
    monkeypatch.setattr(Session, "commit", commit)
    first = c["final"](c["partial_body"])
    assert first.status_code == 200, first.text
    assert first.json()["ack_state"] == "COMPLETED"
    assert first.json()["payment_status"] == ("partially_paid" if charged and remaining else "unpaid" if remaining else "paid")
    for _ in range(3):
        assert c["final"](c["partial_body"]).json() == first.json()
    assert commits == [1]
    assert_settlement(c["db_session"], c["session"].id, balance, charged, remaining)
    current = c["client"].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c["headers"])
    assert current.json()["ack_state"] == first.json()["ack_state"]


@pytest.mark.parametrize("bad", ["review", "version", "cart", "stream", "missing_lock", "uncertain", "unresolved_assertion"])
def test_unverified_final_never_creates_financial_effects(partial_case, bad):
    c = partial_case
    body = c["partial_body"]
    if bad == "review":
        body.update(final_status="REVIEW_REQUIRED", reconcile_status="REVIEW_REQUIRED")
    elif bad == "version":
        body["cart_version"] = 99
    elif bad == "cart":
        body["final_items"][0]["quantity"] = 4
    elif bad == "stream":
        body["interaction_event_ids"][0] = "wrong"
    elif bad == "missing_lock":
        close = c["db_session"].scalar(select(DeviceEvent).where(DeviceEvent.event_type == DeviceEventType.CHECKOUT_STARTED))
        close.payload_json = {**close.payload_json, "lock_confirmed": False}
        c["db_session"].commit()
    elif bad == "uncertain":
        c["db_session"].add(DeviceEvent(cabinet_id=c["cabinet"].id, session_id=c["session"].id,
            device_type="raspberry_pi", device_code=c["cabinet"].device_code,
            event_type=DeviceEventType.DOOR_CLOSED, payload_json={"uncertain_events": 1}))
        c["db_session"].commit()
    else:
        body["reconcile_status"] = "REVIEW_REQUIRED"
    result = c["final"](body)
    assert result.status_code == (422 if bad == "unresolved_assertion" else 200)
    if result.status_code == 200:
        assert result.json()["ack_state"] == "REVIEW_REQUIRED"
    db = c["db_session"]
    db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 50000
    for model in (Order, Debt, DebtRepayment, WalletTransaction, InventoryMovement, PaymentAttempt):
        assert not list(db.scalars(select(model)))


def test_awaiting_events_barrier_then_same_final_settles(checkout_case, monkeypatch):
    c = checkout_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", True)
    from terms_fixtures import accept_test_terms
    accept_test_terms(c["db_session"], c["user"].id)
    c["wallet"].balance = Decimal(50000)
    c["db_session"].commit()
    c["close"]()
    body = c["body"](["interaction-1", "interaction-2"], version=2, quantity=5)
    assert c["final"](body).json()["ack_state"] == "AWAITING_EVENTS"
    assert not list(c["db_session"].scalars(select(Debt)))
    assert not list(c["db_session"].scalars(select(WalletTransaction)))
    assert c["product"](quantity=4).status_code == 201
    assert c["product"](2, "interaction-2", quantity=1).status_code == 201
    assert c["final"](body).json()["payment_status"] == "partially_paid"
    assert_settlement(c["db_session"], c["session"].id, 0, 50000, 10000)


@pytest.mark.parametrize("initial", [0, 50000])
def test_debt_repayment_marks_paid_only_when_fully_collected(partial_case, initial):
    c = partial_case
    c["wallet"].balance = Decimal(initial)
    c["db_session"].commit()
    first = c["final"](c["partial_body"])
    assert first.json()["ack_state"] == "COMPLETED"
    db = c["db_session"]
    db.expire_all()
    debt = db.scalars(select(Debt)).one()
    original = debt.original_amount
    assert topup(c, 5000).status_code == 200
    db.expire_all()
    order = db.get(Order, debt.order_id)
    assert debt.remaining_amount == original - 5000 and order.payment_status == OrderPaymentStatus.PARTIALLY_PAID
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.COMPLETED
    assert topup(c, original - 5000, "repay-rest").status_code == 200
    assert topup(c, original - 5000, "repay-rest").status_code == 200
    db.expire_all()
    assert debt.status == DebtStatus.PAID and debt.remaining_amount == 0
    assert order.payment_status == OrderPaymentStatus.PAID and order.status == OrderStatus.COMPLETED
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.COMPLETED
    assert db.get(Wallet, c["wallet"].id).balance == 0
    assert sum(db.scalars(select(DebtRepayment.amount))) == original
    purchases = list(db.scalars(select(WalletTransaction).where(WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))
    assert sum(p.amount for p in purchases) == initial
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0
    # Checkout completion is independent of repayment; current payment is proven.
    current = c["client"].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c["headers"])
    assert current.json()["ack_state"] == "COMPLETED"
    assert current.json()["payment_status"] == "paid"
    assert current.json()["charged"] == initial and current.json()["debt_original"] == original


@pytest.mark.parametrize("initial", [0, 50000])
@pytest.mark.parametrize("flag", [False, True])
def test_full_order_retry_cannot_bypass_debt_accounting(partial_case, monkeypatch, initial, flag):
    c = partial_case
    c["wallet"].balance = Decimal(initial)
    c["db_session"].commit()
    c["final"](c["partial_body"])
    db = c["db_session"]
    db.expire_all()
    order = db.scalars(select(Order)).one()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", flag)
    before = list(db.execute(select(WalletTransaction.__table__)))
    for key in ("retry-new", f"session-payment:{c['session'].id}"):
        result = c["client"].post(f"/api/v1/payments/orders/{order.id}/pay", headers=auth(c, key), json={})
        assert result.status_code == 409 and "top up" in result.json()["detail"]
    db.expire_all()
    assert list(db.execute(select(WalletTransaction.__table__))) == before
    assert db.get(Wallet, c["wallet"].id).balance == 0


@pytest.mark.parametrize("stage", ["order", "debit", "debt", "cart", "commit", "constraint"])
def test_failed_database_transaction_leaves_no_partial_commit(partial_case, monkeypatch, stage):
    c = partial_case
    if stage in {"commit", "constraint"}:
        def fail(db, *args):
            if stage == "constraint":
                for row in db.new:
                    if isinstance(row, Debt):
                        row.remaining_amount = -1  # Real database CHECK failure after the debit.
            else:
                assert db.scalar(select(Debt)).remaining_amount == 10000
                assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.PARTIALLY_PAID
                raise RuntimeError("database unavailable before commit")
        hook = "before_flush" if stage == "constraint" else "before_commit"
        event.listen(Session, hook, fail)
    else:
        owner, method = {"order": (OrderService, "create_order_from_cart"),
            "debit": (WalletService, "purchase_from_wallet"),
            "debt": (SessionSettlementService, "settle_verified_order"),
            "cart": (SessionCartService, "mark_finalized")}[stage]
        original = getattr(owner, method)
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("database unavailable after flush")
        monkeypatch.setattr(owner, method, fail)
    try:
        if stage == "constraint":
            assert c["final"](c["partial_body"]).status_code == 409
        else:
            with pytest.raises(RuntimeError, match="database unavailable"):
                c["final"](c["partial_body"])
    finally:
        if stage in {"commit", "constraint"}:
            event.remove(Session, hook, fail)
        else:
            monkeypatch.setattr(owner, method, original)
    db = c["db_session"]
    db.expire_all()
    for model in (Order, Debt, WalletTransaction, PaymentAttempt, InventoryMovement, SessionFinalization):
        assert not list(db.scalars(select(model)))
    assert db.get(Wallet, c["wallet"].id).balance == 50000
    assert db.scalar(select(CabinetInventory).where(CabinetInventory.sku == "milo_180ml")).quantity == 10
    assert db.scalar(select(SessionCart)).status == "open"
    assert c["final"](c["partial_body"]).json()["payment_status"] == "partially_paid"
    assert_settlement(db, c["session"].id, 0, 50000, 10000)


def test_expected_failure_rolls_back_money_and_preserves_retryable_final(partial_case, monkeypatch):
    c = partial_case
    original = SessionSettlementService.settle_verified_order
    def fail(*args):
        original(*args)
        raise BusinessValidationError("recoverable failure after debt flush")
    monkeypatch.setattr(SessionSettlementService, "settle_verified_order", fail)
    assert c["final"](c["partial_body"]).json()["ack_state"] == "RETRYABLE_FAILURE"
    db = c["db_session"]
    db.expire_all()
    assert not list(db.scalars(select(Debt))) and not list(db.scalars(select(WalletTransaction)))
    monkeypatch.setattr(SessionSettlementService, "settle_verified_order", original)
    assert c["final"](c["partial_body"]).json()["payment_status"] == "partially_paid"


@pytest.mark.parametrize("initial", [0, 50000, 100000])
def test_concurrent_finalization_is_exactly_once(partial_case, tmp_path, initial):
    c = partial_case
    c["wallet"].balance = Decimal(initial)
    c["db_session"].commit()
    engine = copy_test_database(c["db_session"], tmp_path / "final.db")
    try:
        concurrent_finalize(engine, c, initial)
    finally:
        engine.dispose()


def concurrent_finalize(engine, c, initial):
    session_id, cabinet_id = c["session"].id, c["cabinet"].id
    payload = SessionFinalRequest.model_validate(c["partial_body"])
    barrier = Barrier(4)
    def run(_):
        with Session(engine) as db:
            barrier.wait(timeout=10)
            return SessionFinalizationService(db).process(session_id, payload, cabinet_id=cabinet_id)
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(run, range(4)))
    assert all(r == receipts[0] for r in receipts)
    assert receipts[0]["ack_state"] == "COMPLETED"
    with Session(engine) as db:
        assert_settlement(db, session_id, max(initial - 60000, 0), min(initial, 60000), max(60000 - initial, 0))


def test_topup_racing_finalization_preserves_total_collection(partial_case, tmp_path):
    c = partial_case
    engine = copy_test_database(c["db_session"], tmp_path / "topup-final.db")
    try:
        concurrent_topup_final(engine, c)
    finally:
        engine.dispose()


def concurrent_topup_final(engine, c):
    user_id, session_id, cabinet_id = c["user"].id, c["session"].id, c["cabinet"].id
    payload = SessionFinalRequest.model_validate(c["partial_body"])
    barrier = Barrier(2)
    def final():
        with Session(engine) as db:
            barrier.wait(timeout=10)
            SessionFinalizationService(db).process(session_id, payload, cabinet_id=cabinet_id)
    def credit():
        with Session(engine) as db:
            barrier.wait(timeout=10)
            WalletService(db).topup_wallet(user_id, Decimal(20000), idempotency_key="racing-topup")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(final), pool.submit(credit)]
        for result in futures:
            result.result(timeout=20)
    with Session(engine) as db:
        order = db.scalars(select(Order).where(Order.session_id == session_id)).one()
        assert order.payment_status == OrderPaymentStatus.PAID
        assert db.get(Wallet, c["wallet"].id).balance == 10000
        entries = list(db.scalars(select(WalletTransaction)))
        assert sum(e.amount for e in entries if e.direction.value == "debit") == 60000
        assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0


@pytest.mark.parametrize("debt_enabled,auto_pay", [(False, True), (True, False)])
def test_disabled_flags_preserve_existing_behavior(partial_case, monkeypatch, debt_enabled, auto_pay):
    c = partial_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", debt_enabled)
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", auto_pay)
    result = c["final"](c["partial_body"])
    assert result.json()["ack_state"] == ("PAYMENT_FAILED" if auto_pay else "PAYMENT_REQUIRED")
    db = c["db_session"]
    db.expire_all()
    assert not list(db.scalars(select(Debt))) and not list(db.scalars(select(WalletTransaction)))
    assert db.get(Wallet, c["wallet"].id).balance == 50000
    assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.UNPAID


@pytest.mark.parametrize("balance", [Decimal("50000.50"), Decimal("10000000000")])
def test_invalid_vnd_balance_never_creates_debt_or_capture(partial_case, balance):
    c = partial_case
    c["wallet"].balance = balance
    c["db_session"].commit()
    assert c["final"](c["partial_body"]).json()["ack_state"] == "RETRYABLE_FAILURE"
    c["db_session"].expire_all()
    assert not list(c["db_session"].scalars(select(Debt)))
    assert not list(c["db_session"].scalars(select(WalletTransaction)))
    assert not list(c["db_session"].scalars(select(InventoryMovement)))
    assert c["db_session"].get(Wallet, c["wallet"].id).balance == balance


def test_topup_racing_retry_cannot_double_charge(partial_case, tmp_path):
    c = partial_case
    assert c["final"](c["partial_body"]).json()["payment_status"] == "partially_paid"
    c["db_session"].expire_all()
    order_id = c["db_session"].scalar(select(Order.id))
    engine = copy_test_database(c["db_session"], tmp_path / "repay-retry.db")
    barrier = Barrier(2)
    def retry():
        with Session(engine) as db:
            barrier.wait(timeout=10)
            with pytest.raises(ConflictError, match="debt repayment"):
                PaymentService(db).complete_wallet_payment(order_id, idempotency_key="retry")
    def repay():
        with Session(engine) as db:
            barrier.wait(timeout=10)
            WalletService(db).topup_wallet(c["user"].id, Decimal(10000), idempotency_key="repay")
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(retry), pool.submit(repay)]
            for future in results:
                future.result(timeout=20)
        with Session(engine) as db:
            assert db.get(Order, order_id).payment_status == OrderPaymentStatus.PAID
            assert db.get(Wallet, c["wallet"].id).balance == 0
            assert sum(db.scalars(select(WalletTransaction.amount).where(
                WalletTransaction.transaction_type.in_((WalletTransactionType.PURCHASE, WalletTransactionType.DEBT_REPAYMENT))))) == 60000
    finally:
        engine.dispose()


def test_repayment_failure_rolls_back_order_completion_with_the_money(partial_case, monkeypatch):
    c = partial_case
    c["final"](c["partial_body"])
    original = DebtService._update_order_payment
    def fail(*args):
        original(*args)
        raise RuntimeError("failure after order completion")
    monkeypatch.setattr(DebtService, "_update_order_payment", fail)
    with pytest.raises(RuntimeError, match="failure after order completion"):
        topup(c, 10000)
    db = c["db_session"]
    db.expire_all()
    assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.PARTIALLY_PAID
    assert db.scalar(select(Order)).status == OrderStatus.CONFIRMED
    assert db.scalar(select(ShoppingSession)).status == ShoppingSessionStatus.COMPLETED
    assert db.scalar(select(Debt)).remaining_amount == 10000
    assert not list(db.scalars(select(DebtRepayment)))
    assert len(list(db.scalars(select(WalletTransaction)))) == 1
    assert db.get(Wallet, c["wallet"].id).balance == 0
    monkeypatch.setattr(DebtService, "_update_order_payment", original)
    assert topup(c, 10000).status_code == 200
    db.expire_all()
    assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.PAID
    before = list(db.execute(select(WalletTransaction.__table__)))
    order_id = db.scalar(select(Order.id))
    assert c["client"].post(f"/api/v1/payments/orders/{order_id}/pay", headers=auth(c, "paid-retry"), json={}).status_code == 409
    db.expire_all()
    assert list(db.execute(select(WalletTransaction.__table__))) == before


def test_refund_cannot_exceed_the_fully_recovered_order(partial_case):
    c = partial_case
    c["final"](c["partial_body"])
    db = c["db_session"]
    db.expire_all()
    order_id = db.scalar(select(Order.id))
    with pytest.raises(ConflictError, match="Only paid"):
        PaymentService(db).refund_order_payment(order_id, idempotency_key="refund")
    db.rollback()
    assert topup(c, 10000).status_code == 200
    db.expire_all()
    _, refund, balance = PaymentService(db).refund_order_payment(order_id, idempotency_key="refund")
    assert refund.amount == balance == 60000
    assert db.get(Order, order_id).payment_status == OrderPaymentStatus.REFUNDED
    assert db.scalar(select(Debt)).status == DebtStatus.PAID
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0


def second_stock_session(c, user_factory):
    db = c["db_session"]
    user = user_factory()
    second = ShoppingSession(session_code=uuid4().hex, cabinet_id=c["cabinet"].id,
                             user_id=user.id, status=ShoppingSessionStatus.SHOPPING)
    db.add_all([second, Wallet(user_id=user.id, balance=Decimal(50000))])
    db.commit()
    from terms_fixtures import accept_test_terms
    accept_test_terms(db, user.id)
    def send(kind, payload, identity):
        result = c["client"].post("/api/v1/device-events",
            headers={**c["headers"], "Idempotency-Key": identity}, json={
                "cabinet_id": str(c["cabinet"].id), "session_id": str(second.id),
                "device_type": "raspberry_pi", "device_code": c["cabinet"].device_code,
                "event_type": kind, "correlation_id": identity, "payload_json": payload})
        assert result.status_code == 201, result.text
    for seq, quantity in ((1, 4), (2, 1)):
        send("product_interaction", {"event_id": f"stock-other-{seq}", "interaction_sequence": seq,
             "status": "CONFIRMED", "action": "PICKUP", "sku_id": "milo_180ml", "quantity": quantity,
             "source_shelf": "shelf_1", "placement_status": "CORRECT"}, f"stock-other-{seq}")
    send("checkout_started", {"lock_confirmed": True, "door_closed_at_unix_ms": 1780000000000}, "stock-other-close")
    body = c["body"](["stock-other-1", "stock-other-2"], version=2, quantity=5)
    body.update(session_id=str(second.id), final_event_id=f"{second.id}:final")
    return second.id, SessionFinalRequest.model_validate(body)


def concurrent_stock_final(engine, c, other):
    cases = [(c["session"].id, SessionFinalRequest.model_validate(c["partial_body"])), other]
    # ORM instances belong to the fixture's Session and cannot be loaded from
    # both worker threads. Share only this immutable identity.
    cabinet_id = c["cabinet"].id
    barrier = Barrier(2)
    def run(case):
        with Session(engine) as db:
            barrier.wait(timeout=10)
            return SessionFinalizationService(db).process(case[0], case[1], cabinet_id=cabinet_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, cases))
    assert all(result["payment_status"] == "partially_paid" for result in results)
    with Session(engine) as db:
        stock = db.scalar(select(CabinetInventory).where(CabinetInventory.sku == "milo_180ml"))
        assert stock.quantity == 0
        movements = list(db.scalars(select(InventoryMovement)))
        assert len(movements) == 2
        assert sorted((m.quantity_before, m.quantity_after) for m in movements) == [(5, 0), (10, 5)]
        assert sorted(db.scalars(select(Debt.remaining_amount))) == [10000, 10000]
        assert sorted(db.scalars(select(Wallet.balance))) == [0, 0]
        assert sum(db.scalars(select(WalletTransaction.amount))) == 100000


def test_concurrent_sessions_do_not_lose_shared_stock_updates(partial_case, user_factory, tmp_path):
    c = partial_case
    other = second_stock_session(c, user_factory)
    engine = copy_test_database(c["db_session"], tmp_path / "stock.db")
    try:
        concurrent_stock_final(engine, c, other)
    finally:
        engine.dispose()


@contextmanager
def postgres_copy(c):
    url = os.environ.get("DEBT_PARTIAL_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires an explicitly supplied disposable PostgreSQL database")
    parsed = make_url(url)
    assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("partial_settlement_test_")
    root = create_engine(url)
    try:
        assert not inspect(root).get_table_names(), "Use a disposable database with no public tables only"
        namespace = "partial_case_" + uuid4().hex
        with root.begin() as conn:
            conn.exec_driver_sql(f'CREATE SCHEMA "{namespace}"')
        engine = root.execution_options(schema_translate_map={None: namespace})
        Base.metadata.create_all(engine)
        c["db_session"].commit()
        with engine.begin() as conn:
            for table in Base.metadata.sorted_tables:
                if table.name in {"terms_documents", "terms_policy_state", "terms_consent_evidence"}:
                    continue
                rows = [dict(row) for row in c["db_session"].execute(select(table)).mappings()]
                if rows:
                    conn.execute(table.insert(), rows)
            from terms_fixtures import copy_verified_terms
            copy_verified_terms(c["db_session"], conn)
        yield engine
    finally:
        root.dispose()


def test_postgresql_partial_finalization_concurrency_and_repayment(partial_case):
    c = partial_case
    for initial in (50000, 100000, 0):
        c["wallet"].balance = Decimal(initial)
        c["db_session"].commit()
        with postgres_copy(c) as engine:
            concurrent_finalize(engine, c, initial)
            if initial < 60000:
                with Session(engine) as db:
                    order_id = db.scalar(select(Order.id))
                    with pytest.raises(ConflictError):
                        PaymentService(db).complete_wallet_payment(order_id, idempotency_key="blocked-retry")
                    WalletService(db).topup_wallet(c["user"].id, Decimal(60000-initial), idempotency_key="pg-repay")
                with Session(engine) as db:
                    assert db.get(Order, order_id).payment_status == OrderPaymentStatus.PAID
                    assert db.get(Wallet, c["wallet"].id).balance == 0
                    assert db.scalars(select(Debt)).one().remaining_amount == 0
                    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0
    c["wallet"].balance = Decimal(50000)
    c["db_session"].commit()
    with postgres_copy(c) as engine:
        concurrent_topup_final(engine, c)


def test_postgresql_failure_before_commit_rolls_back_order_debt_and_stock(partial_case):
    c = partial_case
    payload = SessionFinalRequest.model_validate(c["partial_body"])
    with postgres_copy(c) as engine:
        with Session(engine) as db:
            def crash(transaction):
                assert transaction.scalar(select(Debt)).remaining_amount == 10000
                assert transaction.scalar(select(Order)).payment_status == OrderPaymentStatus.PARTIALLY_PAID
                raise RuntimeError("postgres commit failure")
            event.listen(db, "before_commit", crash)
            try:
                with pytest.raises(RuntimeError, match="postgres commit failure"):
                    SessionFinalizationService(db).process(c["session"].id, payload, cabinet_id=c["cabinet"].id)
            finally:
                event.remove(db, "before_commit", crash)
        with Session(engine) as db:
            for model in (Order, Debt, WalletTransaction, PaymentAttempt, InventoryMovement, SessionFinalization):
                assert not list(db.scalars(select(model)))
            assert db.get(Wallet, c["wallet"].id).balance == 50000
            assert db.scalar(select(CabinetInventory).where(CabinetInventory.sku == "milo_180ml")).quantity == 10
            result = SessionFinalizationService(db).process(c["session"].id, payload, cabinet_id=c["cabinet"].id)
            assert result["payment_status"] == "partially_paid"


def test_postgresql_concurrent_shared_stock_decrements(partial_case, user_factory):
    c = partial_case
    other = second_stock_session(c, user_factory)
    with postgres_copy(c) as engine:
        concurrent_stock_final(engine, c, other)
