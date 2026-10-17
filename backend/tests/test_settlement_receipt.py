"""Debt-aware receipts, current REST projection and versioned realtime delivery."""
import asyncio
import copy
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.debt import Debt
from app.models.debt_repayment import DebtRepayment
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order
from app.models.session_cart import SessionCart
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.session_cart_realtime import SessionCartRealtimeService
from app.services.session_finalization_service import SessionFinalizationService
from app.services.session_lifecycle_service import SessionLifecycleService
from app.services.wallet_service import WalletService
from test_partial_settlement import partial_case, auth, topup, postgres_copy
from test_session_finalization import checkout_case


ORIGINAL = ("total", "charged", "debt_original", "debt_id", "wallet_balance_after")


def finish(c, balance=50000):
    c["wallet"].balance = Decimal(balance)
    c["db_session"].commit()
    response = c["final"](c["partial_body"])
    assert response.status_code == 200, response.text
    return response.json()


def current(c):
    result = c["client"].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c["headers"])
    assert result.status_code == 200, result.text
    return result.json()


def lifecycle(c):
    result = c["client"].get(f"/api/v1/sessions/{c['session'].id}/lifecycle", headers=auth(c, "read"))
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize("balance,charged,debt,state,payment,after", [
    (50000, 50000, 10000, "SETTLED_WITH_DEBT", "partially_paid", 0),
    (100000, 60000, 0, "FULLY_PAID", "paid", 40000),
    (0, 0, 60000, "SETTLED_WITH_DEBT", "unpaid", 0),
])
def test_receipt_fields_are_integer_vnd_and_checkout_is_completed(partial_case, balance, charged, debt, state, payment, after):
    c = partial_case
    receipt = finish(c, balance)
    assert receipt["ack_state"] == "COMPLETED"
    expected = dict(total=60000, charged=charged, debt_original=debt, debt_remaining=debt,
                    settlement_state=state, payment_status=payment, wallet_balance_after=after)
    for response in (receipt, current(c), lifecycle(c)):
        assert {key: response[key] for key in expected} == expected
        assert all(type(response[key]) is int for key in ("total", "charged", "debt_original", "debt_remaining", "wallet_balance_after"))
        assert bool(response["debt_id"]) == bool(debt)
    db = c["db_session"]
    db.expire_all()
    record = db.get(SessionFinalization, c["session"].id)
    assert record.status == "COMPLETED" and record.response_json == receipt
    assert record.payload_json == c["partial_body"]
    assert lifecycle(c)["session_status"] == "completed"


@pytest.mark.parametrize("balance", [0, 50000])
def test_repayment_changes_current_state_but_not_original_receipt(partial_case, balance):
    c = partial_case
    receipt = finish(c, balance)
    db = c["db_session"]
    db.expire_all()
    original_payload = copy.deepcopy(db.get(SessionFinalization, c["session"].id).payload_json)
    initial_version = lifecycle(c)["lifecycle_version"]
    assert topup(c, 5000).status_code == 200
    middle = current(c)
    assert middle["debt_remaining"] == receipt["debt_original"] - 5000
    assert middle["payment_status"] == "partially_paid" and middle["settlement_state"] == "SETTLED_WITH_DEBT"
    assert lifecycle(c)["lifecycle_version"] > initial_version
    assert topup(c, middle["debt_remaining"] + 20000, "finish-debt").status_code == 200
    latest = current(c)
    assert latest["ack_state"] == "COMPLETED" and latest["settlement_state"] == "FULLY_PAID"
    assert latest["payment_status"] == "paid" and latest["debt_remaining"] == 0
    assert Decimal(latest["wallet_balance"]) == 20000
    assert {key: latest[key] for key in ORIGINAL} == {key: receipt[key] for key in ORIGINAL}
    assert c["final"](c["partial_body"]).json() == latest
    db.expire_all()
    record = db.get(SessionFinalization, c["session"].id)
    assert record.payload_json == original_payload and record.response_json == receipt
    assert db.scalars(select(Order)).one().payment_status.value == "paid"
    assert sum(db.scalars(select(DebtRepayment.amount))) == receipt["debt_original"]
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0


@pytest.mark.parametrize("bad", ["missing_debt", "debt_amount", "capture_amount", "wrong_owner", "duplicate_capture",
    "total", "review", "awaiting", "retryable", "lock_assertion", "lock_event", "missing_event", "unconfirmed_event",
    "cart", "unsafe_session", "unsafe_phase", "original_receipt"])
def test_inconsistent_or_unsafe_evidence_never_gets_success_ack(partial_case, user_factory, bad):
    c = partial_case
    finish(c)
    db = c["db_session"]
    db.expire_all()
    record, debt = db.get(SessionFinalization, c["session"].id), db.scalars(select(Debt)).one()
    purchase = db.scalars(select(WalletTransaction)).one()
    if bad == "missing_debt":
        db.delete(debt)
    elif bad == "debt_amount":
        debt.original_amount = debt.remaining_amount = 9000
    elif bad == "capture_amount":
        purchase.amount = Decimal(49999)
    elif bad == "wrong_owner":
        purchase.user_id = user_factory().id
    elif bad == "duplicate_capture":
        db.add(WalletTransaction(wallet_id=purchase.wallet_id, user_id=purchase.user_id,
            order_id=purchase.order_id, session_id=purchase.session_id, transaction_code=uuid4().hex,
            transaction_type=WalletTransactionType.DEBIT, direction=purchase.direction, status=purchase.status,
            amount=purchase.amount, balance_before=purchase.balance_before, balance_after=purchase.balance_after))
    elif bad == "total":
        db.scalars(select(Order)).one().final_amount = Decimal(60001)
    elif bad in {"review", "awaiting", "retryable"}:
        record.status = {"review": "REVIEW_REQUIRED", "awaiting": "AWAITING_EVENTS", "retryable": "RETRYABLE_FAILURE"}[bad]
    elif bad == "lock_assertion":
        record.payload_json = {**record.payload_json, "lock_confirmed": False}
    elif bad == "lock_event":
        close = db.scalar(select(DeviceEvent).where(DeviceEvent.event_type == DeviceEventType.CHECKOUT_STARTED))
        close.payload_json = {**close.payload_json, "lock_confirmed": False}
    elif bad in {"missing_event", "unconfirmed_event"}:
        first = db.scalar(select(DeviceEvent).where(DeviceEvent.interaction_sequence == 1))
        if bad == "missing_event":
            db.delete(first)
        else:
            first.payload_json = {**first.payload_json, "status": "UNRESOLVED"}
    elif bad == "cart":
        db.scalars(select(SessionCart)).one().subtotal = Decimal(60001)
    elif bad == "unsafe_session":
        db.get(ShoppingSession, c["session"].id).status = ShoppingSessionStatus.FAILED
    elif bad == "unsafe_phase":
        db.get(ShoppingSession, c["session"].id).checkout_state = "finalizing"
    else:
        record.response_json = {**record.response_json, "charged": 49999}
    db.commit()
    before = list(db.execute(select(WalletTransaction.__table__)))
    result = current(c)
    assert result["ack_state"] != "COMPLETED" and result["settlement_state"] == "REVIEW_REQUIRED"
    assert lifecycle(c)["settlement_state"] == "REVIEW_REQUIRED"
    assert list(db.execute(select(WalletTransaction.__table__))) == before


@pytest.mark.parametrize("bad", ["allocation_missing", "repayment_amount", "repayment_status", "funding_reference"])
def test_repaid_order_requires_traceable_allocation_and_funding_evidence(partial_case, bad):
    c = partial_case
    finish(c)
    assert topup(c, 10000).status_code == 200
    db = c["db_session"]
    db.expire_all()
    debit = db.scalar(select(WalletTransaction).where(WalletTransaction.transaction_type == WalletTransactionType.DEBT_REPAYMENT))
    if bad == "allocation_missing":
        db.delete(db.scalars(select(DebtRepayment)).one())
    elif bad == "repayment_amount":
        debit.amount += 1
    elif bad == "repayment_status":
        debit.status = "failed"
    else:
        debit.reference_id = uuid4()
    db.commit()
    result = current(c)
    assert result["ack_state"] == "REVIEW_REQUIRED" and result["settlement_state"] == "REVIEW_REQUIRED"


def test_older_partial_receipt_can_be_recovered_without_rewriting_history(partial_case):
    c = partial_case
    receipt = finish(c)
    db = c["db_session"]
    db.expire_all()
    record = db.get(SessionFinalization, c["session"].id)
    record.status = "PAYMENT_REQUIRED"
    record.response_json = {k: v for k, v in receipt.items() if k not in {*ORIGINAL, "debt_remaining", "settlement_state"}}
    record.response_json = {**record.response_json, "ack_state": "PAYMENT_REQUIRED"}
    session = db.get(ShoppingSession, c["session"].id)
    session.status, session.checkout_state = ShoppingSessionStatus.PENDING_CHECKOUT, "pending_checkout"
    db.commit()
    saved = copy.deepcopy(record.response_json)
    recovered = current(c)
    assert recovered["ack_state"] == "COMPLETED" and recovered["historical_ack_state"] == "PAYMENT_REQUIRED"
    assert recovered["debt_original"] == recovered["debt_remaining"] == 10000
    db.expire_all()
    assert record.response_json == saved and record.status == "PAYMENT_REQUIRED"
    assert len(list(db.scalars(select(WalletTransaction)))) == 1


def authenticate(ws, c):
    ws.send_json({"type": "authenticate", "access_token": auth(c, "read")["Authorization"].split()[1], "include_lifecycle": True})
    assert ws.receive_json()["type"] == "temp_cart.connected"
    assert ws.receive_json()["type"] == "temp_cart.snapshot"
    event = ws.receive_json()
    assert event["type"] == "session.status.snapshot"
    return event["data"]


def test_realtime_receipt_repayment_and_rest_reconnect_use_current_versions(partial_case):
    c = partial_case
    path = f"/api/v1/ws/sessions/{c['session'].id}/temp-cart"
    with c["client"].websocket_connect(path) as ws:
        first = authenticate(ws, c)
        receipt = finish(c)
        settled = ws.receive_json()
        assert settled["type"] == "session.status"
        data = settled["data"]
        assert data["settlement_state"] == "SETTLED_WITH_DEBT" and data["payment_status"] == "partially_paid"
        assert data["lifecycle_version"] > first["lifecycle_version"]
        assert data["charged"] == receipt["charged"] == 50000
        assert topup(c, 5000).status_code == 200
        partial = ws.receive_json()["data"]
        assert partial["debt_remaining"] == 5000 and partial["lifecycle_version"] > data["lifecycle_version"]
        assert topup(c, 5000, "rest").status_code == 200
        paid = ws.receive_json()["data"]
        assert paid["payment_status"] == "paid" and paid["settlement_state"] == "FULLY_PAID"
        assert paid["lifecycle_version"] > partial["lifecycle_version"]
        assert topup(c, 5000, "rest").status_code == 200
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}  # Replay emitted no extra result.
    with c["client"].websocket_connect(path) as ws:
        recovered = authenticate(ws, c)
    rest = lifecycle(c)
    assert recovered["lifecycle_version"] == rest["lifecycle_version"] == paid["lifecycle_version"]
    for key in (*ORIGINAL, "debt_remaining", "payment_status", "settlement_state"):
        assert recovered[key] == rest[key] == paid[key]


def test_failed_final_or_topup_never_publishes_uncommitted_settlement(partial_case, monkeypatch):
    c = partial_case
    published = []
    original_publish = SessionLifecycleService.publish_from_thread
    monkeypatch.setattr(SessionLifecycleService, "publish_from_thread", lambda *args, **kwargs: published.append(1))
    original_commit = Session.commit
    def fail(*args):
        raise RuntimeError("commit failed")
    monkeypatch.setattr(Session, "commit", fail)
    with pytest.raises(RuntimeError, match="commit failed"):
        c["final"](c["partial_body"])
    assert not published
    monkeypatch.setattr(Session, "commit", original_commit)
    finish(c)
    assert published == [1]
    published.clear()
    monkeypatch.setattr(Session, "commit", fail)
    with pytest.raises(RuntimeError, match="commit failed"):
        topup(c, 10000)
    assert not published
    monkeypatch.setattr(SessionLifecycleService, "publish_from_thread", original_publish)


def test_reordered_and_duplicate_websocket_snapshots_cannot_regress_receipt(partial_case):
    c = partial_case
    finish(c)
    service = SessionLifecycleService(c["db_session"])
    older = service.get(c["session"].id)
    assert topup(c, 10000).status_code == 200
    latest = service.get(c["session"].id)
    class Socket:
        def __init__(self):
            self.events = []
        async def send_json(self, event):
            self.events.append(event)
    async def run():
        hub, socket = SessionCartRealtimeService(), Socket()
        await hub.subscribe(c["session"].id, socket)
        await hub.subscribe_lifecycle_snapshot(c["session"].id, socket, lambda: latest)
        await asyncio.gather(hub.broadcast_lifecycle(older), hub.broadcast_lifecycle(latest))
        await hub.broadcast_lifecycle(older.model_copy(update={"lifecycle_version": None}))
        assert len(socket.events) == 1
        assert socket.events[0]["data"]["payment_status"] == "paid"
        assert socket.events[0]["data"]["debt_remaining"] == 0
    asyncio.run(run())


def test_flag_off_retains_legacy_insufficient_balance_behavior(partial_case, monkeypatch):
    c = partial_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    receipt = finish(c)
    assert receipt["ack_state"] == "PAYMENT_FAILED"
    assert receipt["settlement_state"] is None
    c["db_session"].expire_all()
    assert not list(c["db_session"].scalars(select(Debt)))
    assert not list(c["db_session"].scalars(select(WalletTransaction)))


def test_postgresql_receipt_and_repayment_projection(partial_case):
    c = partial_case
    with postgres_copy(c) as engine:
        from app.schemas.session_finalization import SessionFinalRequest
        with Session(engine) as db:
            receipt = SessionFinalizationService(db).process(c["session"].id,
                SessionFinalRequest.model_validate(c["partial_body"]), cabinet_id=c["cabinet"].id)
            assert receipt["ack_state"] == "COMPLETED" and receipt["debt_remaining"] == 10000
            WalletService(db).topup_wallet(c["user"].id, Decimal(10000), idempotency_key="receipt-repay")
        with Session(engine) as db:
            latest = SessionFinalizationService(db).current_ack(c["session"].id, cabinet_id=c["cabinet"].id)
            assert latest["payment_status"] == "paid" and latest["debt_remaining"] == 0
            assert latest["charged"] == 50000 and latest["debt_original"] == 10000
            assert db.get(SessionFinalization, c["session"].id).response_json == receipt


@pytest.mark.parametrize('state,phase', [('AWAITING_EVENTS', 'awaiting_events'), ('RETRYABLE_FAILURE', 'finalizing')])
def test_unsettled_processing_keeps_existing_lifecycle_progress(checkout_case, state, phase):
    c = checkout_case
    c['close']()
    db = c['db_session']
    session = db.get(ShoppingSession, c['session'].id)
    session.checkout_state = phase
    session.checkout_version += 1
    receipt = {'ack_state': state, 'session_id': str(session.id), 'final_event_id': f'{session.id}:final'}
    db.add(SessionFinalization(session_id=session.id, final_event_id=receipt['final_event_id'],
        status=state, payload_json=c['body'](), response_json=receipt))
    db.commit()
    progress = lifecycle(c)
    assert progress['status'] == phase and progress['settlement_state'] is None
    assert current(c)['ack_state'] == state
    assert not list(db.scalars(select(WalletTransaction)))


@pytest.mark.parametrize('empty', [False, True])
def test_orphan_capture_cannot_authorize_a_completed_ack(checkout_case, monkeypatch, empty):
    c = checkout_case
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    if not empty:
        assert c['product']().status_code == 201
    c['close']()
    payload = c['body']([] if empty else None, version=0 if empty else 1, quantity=0 if empty else 1)
    assert c['final'](payload).json()['ack_state'] == 'COMPLETED'
    db = c['db_session']
    db.add(WalletTransaction(wallet_id=c['wallet'].id, user_id=c['user'].id,
        session_id=c['session'].id, transaction_code=uuid4().hex,
        transaction_type=WalletTransactionType.DEBIT, direction='debit', status='completed',
        amount=Decimal(1), balance_before=Decimal(100000), balance_after=Decimal(99999)))
    db.commit()
    assert current(c)['ack_state'] == 'REVIEW_REQUIRED'
    assert lifecycle(c)['settlement_state'] == 'REVIEW_REQUIRED'
