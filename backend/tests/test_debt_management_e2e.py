"""Acceptance journeys through the real Backend and unchanged Pi gate code."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, settings
from app.models.debt import Debt, DebtStatus
from app.models.debt_reminder_event import DebtReminderEvent
from app.models.debt_repayment import DebtRepayment
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.shopping_session import ShoppingSession
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.debt_processing_service import DebtProcessingJob, utc
from app.services.wallet_service import WalletService
from test_partial_settlement import partial_case, auth, topup
from test_session_finalization import checkout_case
from test_settlement_pi_compatibility import prepare, connect, restart, release_safely
from edge.pi_gateway.tests.test_checkout import pipeline


def summary(c):
    response = c["client"].get("/api/v1/debts/summary", headers=auth(c, "read"))
    assert response.status_code == 200, response.text
    return response.json()


def unlock(c):
    return c["client"].post("/api/v1/sessions/request-unlock", headers=auth(c, "unlock"),
        json={"cabinet_code": c["cabinet"].cabinet_code})


def test_partial_pi_ack_lost_response_restart_unlock_guard_and_duplicate_topup(partial_case, pipeline, monkeypatch):
    c, p = partial_case, pipeline
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 20000)
    controller, final = prepare(p, c, 50000)
    backend, sent = connect(p, c, lose_first_response=True)
    assert not backend._send_queue_item(final)
    backend, retried = connect(p, c)
    controller = restart(p, backend)
    controller._backend = backend
    p.queue.mark_failed(final.id, error="test lost response", retry_delay_seconds=0)
    assert backend._send_queue_item(p.queue.get_by_id(final.id))
    assert sent == retried == [final.payload]
    ack = backend.session_final_ack(p.session_id)
    assert (ack["charged"], ack["debt_original"], ack["debt_remaining"], ack["payment_status"]) == (50000, 10000, 10000, "partially_paid")
    release_safely(controller)
    denied = unlock(c)
    assert denied.status_code == 409 and denied.json()["error"]["code"] == "UNPAID_ORDER_EXISTS"
    assert denied.json()["error"]["details"]["required_topup"] == 30000
    assert c["client"].get("/api/v1/device/pending-unlock", headers=c["headers"]).json() is None

    first = topup(c, 50000, "lost-topup-response")  # Client discards this response.
    repeated = topup(c, 50000, "lost-topup-response")
    assert first.status_code == repeated.status_code == 200 and first.json() == repeated.json()
    assert Decimal(repeated.json()["wallet"]["balance"]) == 40000
    current = c["client"].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c["headers"]).json()
    assert current["charged"] == 50000 and current["debt_original"] == 10000
    assert current["debt_remaining"] == 0 and current["payment_status"] == "paid"
    # Replaying the original Pi final after repayment cannot capture anything.
    again = c["final"](final.payload)
    assert again.status_code == 200
    db = c["db_session"]
    db.expire_all()
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(Debt)))) == 1
    assert len(list(db.scalars(select(DebtRepayment)))) == 1
    assert len(list(db.scalars(select(InventoryMovement)))) == 1
    assert sum(db.scalars(select(WalletTransaction.amount).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE))) == 50000
    assert len(list(db.scalars(select(WalletTransaction)))) == 3
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0
    assert summary(c)["purchase_eligible"]
    assert unlock(c).status_code == 201
    pending = c["client"].get("/api/v1/device/pending-unlock", headers=c["headers"])
    assert pending.status_code == 200 and pending.json()["user_id"] == str(c["user"].id)


def test_required_topup_sequence_after_authoritative_partial_settlement(partial_case, monkeypatch):
    c = partial_case
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 20000)
    assert c["final"](c["partial_body"]).status_code == 200
    assert summary(c)["required_topup"] == 30000
    assert unlock(c).status_code == 409
    assert topup(c, 10000, "repay-only").status_code == 200
    assert summary(c)["required_topup"] == 20000
    assert unlock(c).json()["error"]["code"] == "INSUFFICIENT_BALANCE_TO_UNLOCK"
    assert topup(c, 20000, "fund-minimum").status_code == 200
    assert summary(c)["required_topup"] == 0 and summary(c)["purchase_eligible"]
    assert unlock(c).status_code == 201


def test_real_settlement_debt_reminders_writeoff_guard_and_recovery(partial_case):
    c = partial_case
    assert c["final"](c["partial_body"]).status_code == 200
    db = c["db_session"]
    db.expire_all()
    debt = db.scalar(select(Debt))
    anchor = utc(debt.created_at)
    # Fixture's own disposable database; the job opens fresh Sessions.
    factory = sessionmaker(db.get_bind(), expire_on_commit=False)
    config = Settings(_env_file=None, DEBT_SETTLEMENT_ENABLED=True, DEBT_PROCESSING_JOB_ENABLED=True)
    job = DebtProcessingJob(factory, config=config)
    assert job.run(now=anchor + timedelta(days=7)).reminders == 3
    assert job.run(now=anchor + timedelta(days=8)).reminders == 0
    assert job.run(now=anchor + timedelta(days=30)).written_off == 1
    db.expire_all()
    debt = db.get(Debt, debt.id)
    assert debt.status == DebtStatus.WRITTEN_OFF
    written = debt.written_off_at
    assert unlock(c).json()["error"]["code"] == "UNPAID_ORDER_EXISTS"
    assert topup(c, 50000, "collect-writtenoff").status_code == 200
    db.expire_all()
    assert debt.status == DebtStatus.PAID and debt.remaining_amount == 0
    assert debt.written_off_at == written
    assert len(list(db.scalars(select(DebtReminderEvent)))) == 3
    assert job.run(now=anchor + timedelta(days=60)).reminders == 0
    assert db.get(Wallet, c["wallet"].id).balance == 40000


def test_review_required_pi_gate_never_creates_order_charge_or_debt(partial_case, pipeline):
    c, p = partial_case, pipeline
    controller, final = prepare(p, c, 50000, review=True)
    backend, _ = connect(p, c)
    controller._backend = backend
    assert backend._send_queue_item(final)
    assert backend.session_final_ack(p.session_id)["ack_state"] == "REVIEW_REQUIRED"
    controller._hardware.door_state = "closed"
    controller._hardware.lock_state = "locked"
    controller._maybe_finalize_session()
    assert controller.session is not None
    db = c["db_session"]
    db.expire_all()
    for model in (Debt, Order, WalletTransaction, DebtRepayment):
        assert list(db.scalars(select(model))) == []
    assert db.get(Wallet, c["wallet"].id).balance == 50000
