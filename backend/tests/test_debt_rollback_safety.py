"""Creation-flag rollback never forgives debt; all stores are disposable."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import UnlockValidationError
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.order import Order, OrderPaymentStatus
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.services.debt_service import DebtService
from app.services.shopping_session_service import ShoppingSessionService
from app.services.wallet_service import WalletService
from test_debt_repayment import debt_case
from test_partial_settlement import partial_case, topup, postgres_copy
from test_debt_management_e2e import summary, unlock
from test_session_finalization import checkout_case
from test_wallet_balance_guard import unlock_case, copy_test_database


@pytest.mark.parametrize("written_off", [False, True])
def test_real_partial_settlement_then_flag_off_restart_repayment(partial_case, monkeypatch, written_off):
    c = partial_case
    assert c["final"](c["partial_body"]).status_code == 200
    db = c["db_session"]
    db.expire_all()
    debt = db.scalar(select(Debt))
    assert debt.original_amount == debt.remaining_amount == 10000
    if written_off:
        from datetime import datetime, timezone
        debt.status = DebtStatus.WRITTEN_OFF
        debt.written_off_at = datetime.now(timezone.utc)
        db.commit()
    db.refresh(debt)  # SQLite stores UTC timestamps without a timezone suffix.
    historical_writeoff = debt.written_off_at
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 12000)
    state = summary(c)
    assert state["outstanding_debt_total"] == 10000 and state["required_topup"] == 22000
    assert not state["purchase_eligible"] and not state["terms_required"]
    denied = unlock(c)
    assert denied.status_code == 409
    assert denied.json()["error"]["details"]["blockers"] == [
        "UNPAID_ORDER_EXISTS", "OUTSTANDING_DEBT", "INSUFFICIENT_BALANCE_TO_UNLOCK"]
    assert c["client"].get("/api/v1/device/pending-unlock", headers=c["headers"]).json() is None
    first = topup(c, 50000, "off-lost-response")
    assert first.status_code == 200 and Decimal(first.json()["wallet"]["balance"]) == 40000
    db.expire_all()
    assert debt.remaining_amount == 0 and debt.status == DebtStatus.PAID
    assert debt.written_off_at == historical_writeoff
    # New service / DB Session after the response was lost (no process-local state).
    with Session(db.get_bind()) as restarted:
        wallet, transaction = WalletService(restarted).topup_wallet(c["user"].id, Decimal(50000),
            idempotency_key="off-lost-response")
        assert wallet.balance == 40000 and transaction.amount == 50000
    assert topup(c, 50000, "off-lost-response").json() == first.json()
    final = c["final"](c["partial_body"])
    assert final.status_code == 200
    assert (final.json()["charged"], final.json()["debt_original"], final.json()["debt_remaining"]) == (50000, 10000, 0)
    db.expire_all()
    assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.PAID
    assert len(list(db.scalars(select(DebtRepayment)))) == 1
    assert len(list(db.scalars(select(WalletTransaction)))) == 3
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0
    assert summary(c)["purchase_eligible"] and unlock(c).status_code == 201


@pytest.mark.parametrize("flow", ["static", "dynamic"])
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("balance", [11999, 12000])
def test_configurable_minimum_boundaries(unlock_case, monkeypatch, flow, enabled, balance):
    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 12000)
    if enabled:
        from terms_fixtures import accept_test_terms
        accept_test_terms(c["db_session"], c["user"].id)
    c["fund"](balance)
    state = c["client"].get("/api/v1/debts/summary", headers=c["headers"]).json()
    assert state["minimum_balance"] == 12000
    assert state["required_topup"] == 12000 - balance
    response = c["unlock"](flow)
    assert response.status_code == (409 if balance == 11999 else 201), response.text
    if balance == 11999:
        details = response.json()["error"]["details"]
        assert details["minimum_balance"] == 12000 and details["required_topup"] == 1
        assert details["blockers"] == ["INSUFFICIENT_BALANCE_TO_UNLOCK"]


def test_flag_off_required_topup_sequence_with_12000_minimum(partial_case, monkeypatch):
    c = partial_case
    assert c["final"](c["partial_body"]).status_code == 200
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 12000)
    assert summary(c)["required_topup"] == 22000
    assert topup(c, 10000, "repay").status_code == 200
    assert summary(c)["required_topup"] == 12000
    assert unlock(c).json()["error"]["code"] == "INSUFFICIENT_BALANCE_TO_UNLOCK"
    assert topup(c, 11999, "fund").status_code == 200
    assert summary(c)["required_topup"] == 1 and unlock(c).status_code == 409
    assert topup(c, 1, "boundary").status_code == 200
    assert summary(c)["purchase_eligible"] and unlock(c).status_code == 201


@pytest.mark.parametrize("operation", ["static", "dynamic", "pending", "topup"])
def test_debt_read_failure_is_never_treated_as_zero_debt(unlock_case, monkeypatch, operation,
                                                      device_headers_for_cabinet):
    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    c["fund"](12000)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 12000)
    if operation == "pending":
        assert c["unlock"]("static").status_code == 201
    def unavailable(*args, **kwargs):
        raise OperationalError("TEST debt read", {}, RuntimeError("database unavailable"))
    monkeypatch.setattr(DebtService, "get_outstanding_debts", unavailable)
    with pytest.raises(OperationalError):
        if operation == "pending":
            c["client"].get("/api/v1/device/pending-unlock",
                headers=device_headers_for_cabinet(c["cabinet"]))
        elif operation == "topup":
            c["client"].post(f"/api/v1/wallets/users/{c['user'].id}/topup",
                headers={**c["headers"], "Idempotency-Key": "db-down"}, json={"amount": "50000"})
        else:
            c["unlock"](operation)
    c["db_session"].expire_all()
    assert c["db_session"].scalar(select(Wallet)).balance == 12000
    assert not list(c["db_session"].scalars(select(WalletTransaction)))
    sessions = list(c["db_session"].scalars(select(ShoppingSession)))
    assert len(sessions) == (1 if operation == "pending" else 0)
    # Failed pending reads neither release authorization nor pretend to cancel it.
    if sessions:
        assert sessions[0].status == ShoppingSessionStatus.AUTHORIZED


@pytest.mark.parametrize("incoming", [5000, 22000])
@pytest.mark.parametrize("database", ["sqlite", "postgresql"])
def test_topup_and_unlock_serialize_before_authorization(debt_case, cabinet_factory, monkeypatch,
                                                       tmp_path, incoming, database):
    c = debt_case
    debt = c["debt"]()
    cabinet = cabinet_factory()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 12000)
    if database == "postgresql":
        with postgres_copy({"db_session": c["db"]}) as engine:
            concurrent_admission(engine, c, cabinet, debt.id, incoming, monkeypatch)
    else:
        engine = copy_test_database(c["db"], tmp_path / "off-admission.db")
        try:
            concurrent_admission(engine, c, cabinet, debt.id, incoming, monkeypatch)
        finally:
            engine.dispose()


def concurrent_admission(engine, c, cabinet, debt_id, incoming, monkeypatch):
    credited, release, started = Event(), Event(), Event()
    original = WalletService.credit_wallet
    user_id, wallet_id, cabinet_code = c["user"].id, c["wallet"].id, cabinet.cabinet_code
    def pause_after_credit(*args, **kwargs):
        result = original(*args, **kwargs)
        credited.set()
        assert release.wait(timeout=15)
        return result
    monkeypatch.setattr(WalletService, "credit_wallet", pause_after_credit)
    def topup_request():
        with Session(engine) as db:
            WalletService(db).topup_wallet(user_id, Decimal(incoming), idempotency_key="race-off")
    def unlock_request():
        with Session(engine) as db:
            started.set()
            try:
                ShoppingSessionService(db).request_unlock_for_cabinet(cabinet_code, user_id)
                return "authorized"
            except UnlockValidationError as error:
                db.rollback()
                return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        credit_future = pool.submit(topup_request)
        try:
            assert credited.wait(timeout=10)
            admission = pool.submit(unlock_request)
            assert started.wait(timeout=10)
            # Credit is uncommitted; neither its temporary balance nor unpaid
            # debt can be used to authorize a purchase.
            assert not admission.done()
        finally:
            release.set()
        credit_future.result(timeout=20)
        result = admission.result(timeout=20)
    with Session(engine) as db:
        assert result == ("UNPAID_ORDER_EXISTS" if incoming == 5000 else "authorized")
        assert db.get(Debt, debt_id).remaining_amount == (5000 if incoming == 5000 else 0)
        assert db.get(Wallet, wallet_id).balance == (0 if incoming == 5000 else 12000)
        assert len(list(db.scalars(select(ShoppingSession)))) == (0 if incoming == 5000 else 1)
        assert len(list(db.scalars(select(DebtRepayment)))) == 1
        assert WalletService(db).reconcile_wallet(wallet_id).mismatch_count == 0
