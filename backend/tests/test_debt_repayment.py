"""Financial effects must survive together or not at all; no real databases."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event, func, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.api.v1.endpoints.wallets import topup_wallet as topup_endpoint
from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.session_finalization import SessionFinalization
from app.models.session_cart import SessionCart
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.user import User
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.wallet import WalletTopUpRequest
from app.services.debt_service import DebtService, whole_vnd
from app.services.idempotency_service import IdempotencyService
from app.services.session_balance_service import SessionBalanceService
from app.services.wallet_service import WalletService
from starlette.requests import Request
from test_wallet_balance_guard import copy_test_database


NOW = datetime.now(timezone.utc)


@pytest.fixture
def debt_case(db_session, user_factory, client, auth_headers_for_user, monkeypatch):
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    user = user_factory()
    wallet = WalletService(db_session).create_wallet(user.id)
    path = f"/api/v1/wallets/users/{user.id}/topup"

    def debt(amount=10000, *, remaining=None, status=DebtStatus.OPEN, created_at=NOW, identity=None, session=None):
        order = Order(order_code=uuid4().hex, user_id=user.id, wallet_id=wallet.id,
                      session_id=session.id if session else None, status=OrderStatus.CONFIRMED,
                      final_amount=Decimal(amount))
        db_session.add(order)
        db_session.flush()
        row = Debt(id=identity or uuid4(), user_id=user.id, order_id=order.id,
                   session_id=session.id if session else None,
                   original_amount=amount, remaining_amount=amount if remaining is None else remaining,
                   status=status, created_at=created_at, due_at=NOW, write_off_at=NOW,
                   written_off_at=NOW if status == DebtStatus.WRITTEN_OFF else None)
        db_session.add(row)
        db_session.commit()
        return row

    def topup(amount, key="topup-1"):
        return client.post(path, json={"amount": str(amount)},
                           headers={**auth_headers_for_user(user), "Idempotency-Key": key})

    return dict(db=db_session, user=user, wallet=wallet, debt=debt, topup=topup, path=path)


def ledger_chain(db, wallet_id):
    entries = list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.wallet_id == wallet_id).order_by(WalletTransaction.created_at, WalletTransaction.id)))
    previous = Decimal(0)
    for entry in entries:
        assert entry.balance_before == previous
        previous += entry.amount if entry.direction.value == "credit" else -entry.amount
        assert entry.balance_after == previous and previous >= 0
    assert previous == db.get(Wallet, wallet_id).balance
    assert WalletService(db).reconcile_wallet(wallet_id).mismatch_count == 0
    return entries


@pytest.mark.parametrize("incoming,remaining,balance", [(50000, 0, 40000), (5000, 5000, 0), (10000, 0, 0)])
@pytest.mark.parametrize("written_off", [False, True])
@pytest.mark.parametrize("enabled", [True, False])
def test_incoming_topup_repays_debt_and_retains_audit(debt_case, incoming, remaining, balance, written_off, monkeypatch, enabled):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    debt = c["debt"](status=DebtStatus.WRITTEN_OFF if written_off else DebtStatus.OPEN)
    result = c["topup"](incoming)
    assert result.status_code == 200, result.text
    assert set(result.json()) == {"wallet", "transaction"}
    assert Decimal(result.json()["wallet"]["balance"]) == balance
    assert result.json()["transaction"]["transaction_type"] == "topup"
    assert Decimal(result.json()["transaction"]["amount"]) == incoming
    c["db"].expire_all()
    assert debt.remaining_amount == remaining
    assert debt.status == (DebtStatus.PAID if remaining == 0 else DebtStatus.PARTIALLY_PAID)
    assert debt.written_off_at == (NOW.replace(tzinfo=None) if written_off else None)
    assert debt.due_at == NOW.replace(tzinfo=None) and debt.write_off_at == NOW.replace(tzinfo=None)
    order = c["db"].get(Order, debt.order_id)
    assert order.payment_status == (OrderPaymentStatus.PAID if remaining == 0 else OrderPaymentStatus.PARTIALLY_PAID)
    assert order.status == (OrderStatus.COMPLETED if remaining == 0 else OrderStatus.CONFIRMED)
    entries = ledger_chain(c["db"], c["wallet"].id)
    assert [e.transaction_type for e in entries] == [WalletTransactionType.TOPUP, WalletTransactionType.DEBT_REPAYMENT]
    assert entries[1].amount == min(incoming, 10000)
    assert entries[1].order_id is None and entries[1].session_id is None
    assert entries[1].reference_id == entries[0].id
    allocation = c["db"].scalars(select(DebtRepayment)).one()
    assert allocation.debt_id == debt.id and allocation.wallet_transaction_id == entries[1].id
    assert allocation.amount == entries[1].amount
    record = c["db"].scalars(select(IdempotencyKey)).one()
    assert record.status == IdempotencyKeyStatus.COMPLETED and record.response_body == result.json()


@pytest.mark.parametrize("enabled", [True, False])
def test_fifo_ties_written_off_and_multiple_allocations(debt_case, monkeypatch, enabled):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    last = c["debt"](8000, created_at=NOW + timedelta(days=1))
    second = c["debt"](10000, created_at=NOW, identity=UUID(int=2))
    first = c["debt"](6000, created_at=NOW, identity=UUID(int=1), status=DebtStatus.WRITTEN_OFF)
    assert [d.id for d in DebtService(c["db"]).get_outstanding_debts(c["user"].id)] == [first.id, second.id, last.id]
    assert c["topup"](11000).status_code == 200
    c["db"].expire_all()
    assert [d.remaining_amount for d in (first, second, last)] == [0, 5000, 8000]
    allocations = list(c["db"].scalars(select(DebtRepayment)))
    assert {a.debt_id: a.amount for a in allocations} == {first.id: 6000, second.id: 5000}
    assert len({a.wallet_transaction_id for a in allocations}) == 1
    ledger_chain(c["db"], c["wallet"].id)


def test_existing_wallet_funds_are_preserved_and_paid_debts_excluded(debt_case, monkeypatch):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    assert c["topup"](20000, "prior-funds").status_code == 200
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    active = c["debt"]()
    c["debt"](remaining=0, status=DebtStatus.PAID)
    assert c["topup"](5000).status_code == 200
    c["db"].expire_all()
    assert c["wallet"].balance == 20000 and active.remaining_amount == 5000
    assert [d.id for d in DebtService(c["db"]).get_outstanding_debts(c["user"].id)] == [active.id]
    ledger_chain(c["db"], c["wallet"].id)


def test_flag_off_without_debt_keeps_original_topup_behavior(debt_case, monkeypatch):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    # Legacy internal callers without debt still need no new idempotency contract.
    WalletService(c["db"]).topup_wallet(c["user"].id, Decimal(50000))
    c["db"].expire_all()
    assert c["wallet"].balance == 50000
    assert c["db"].scalar(select(func.count()).select_from(DebtRepayment)) == 0
    assert ledger_chain(c["db"], c["wallet"].id)[0].metadata_json == {"source": "mock_topup"}


def historical_credit(c, key):
    """Pre-7B.1 OFF-mode ledger fixture: never reinterpret committed history."""
    WalletService(c["db"]).credit_wallet(wallet=c["wallet"], amount=Decimal(50000),
        transaction_type=WalletTransactionType.TOPUP, transaction_code_prefix="TOPUP",
        idempotency_key=key, reference_type="wallet_topup", reference_id=c["wallet"].id,
        description="TEST historical credit", metadata_json={"source": "mock_topup"})
    c["db"].commit()


@pytest.mark.parametrize("enabled_on_replay", [True, False])
def test_replay_after_restart_and_later_debt_returns_original_response(debt_case, monkeypatch, enabled_on_replay):
    c = debt_case
    c["debt"]()
    first = c["topup"](50000)
    assert first.status_code == 200
    later = c["debt"](20000)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled_on_replay)
    replay = c["topup"](50000)
    assert replay.status_code == 200 and replay.json() == first.json()
    c["db"].expire_all()
    assert later.remaining_amount == 20000
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 2
    assert c["topup"](50001).status_code == 409


def test_replay_of_flag_off_topup_does_not_retroactively_collect(debt_case, monkeypatch):
    c = debt_case
    debt = c["debt"]()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    historical_credit(c, "topup-1")
    first = c["topup"](50000)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    assert c["topup"](50000).json() == first.json()
    # Also defend the internal service replay path without an HTTP response row.
    WalletService(c["db"]).topup_wallet(c["user"].id, Decimal(50000), idempotency_key="topup-1")
    c["db"].expire_all()
    assert debt.remaining_amount == 10000 and c["wallet"].balance == 50000
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 1


def test_legacy_commit_before_response_gap_recovers_without_collecting_again(debt_case, monkeypatch):
    c = debt_case
    debt = c["debt"]()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    IdempotencyService(c["db"]).begin(key="legacy", method="POST", path=c["path"],
        body=WalletTopUpRequest(amount=Decimal(50000)))
    historical_credit(c, "legacy")
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    result = c["topup"](50000, "legacy")
    assert result.status_code == 200
    assert c["topup"](50000, "legacy").json() == result.json()
    c["db"].expire_all()
    assert debt.remaining_amount == 10000 and c["wallet"].balance == 50000
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 1


def test_processing_request_without_committed_topup_remains_a_conflict(debt_case):
    c = debt_case
    IdempotencyService(c["db"]).begin(key="in-flight", method="POST", path=c["path"],
        body=WalletTopUpRequest(amount=Decimal(50000)))
    c["db"].commit()
    assert c["topup"](50000, "in-flight").status_code == 409
    assert not list(c["db"].scalars(select(WalletTransaction)))


def test_concurrent_legacy_response_recovery_is_idempotent(debt_case, monkeypatch, tmp_path):
    c = debt_case
    debt = c["debt"]()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    IdempotencyService(c["db"]).begin(key="legacy-concurrent", method="POST", path=c["path"],
        body=WalletTopUpRequest(amount=Decimal(50000)))
    historical_credit(c, "legacy-concurrent")
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    user_id, wallet_id, debt_id = c["user"].id, c["wallet"].id, debt.id
    engine = copy_test_database(c["db"], tmp_path / "legacy.db")
    barrier = Barrier(4)
    def run(_):
        with Session(engine) as db:
            barrier.wait(timeout=10)
            request = Request({"type": "http", "method": "POST", "path": c["path"], "headers": []})
            return topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(50000)), db,
                                  db.get(User, user_id), request, "legacy-concurrent").body
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert len(set(pool.map(run, range(4)))) == 1
        with Session(engine) as db:
            assert db.get(Debt, debt_id).remaining_amount == 10000
            assert db.get(Wallet, wallet_id).balance == 50000
            assert len(ledger_chain(db, wallet_id)) == 1
    finally:
        engine.dispose()


def test_zero_allocation_topup_cannot_later_collect_new_debts(debt_case):
    c = debt_case
    assert c["topup"](50000).status_code == 200
    debt = c["debt"]()
    transaction = c["db"].scalars(select(WalletTransaction)).one()
    assert transaction.metadata_json["debt_allocations"] == []
    assert DebtService(c["db"]).repay_from_topup(c["wallet"], transaction) == 0
    c["db"].commit()
    assert debt.remaining_amount == 10000 and c["wallet"].balance == 50000
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 1


def test_repayment_replay_and_later_topup_preserve_all_prior_ledger_rows(debt_case):
    c = debt_case
    debt = c["debt"]()
    assert c["topup"](5000).status_code == 200
    c["db"].expire_all()
    table = WalletTransaction.__table__
    before = c["db"].execute(select(table).order_by(table.c.created_at)).all()
    first = c["db"].scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.TOPUP)).one()
    assert c["topup"](50000, "later").status_code == 200
    c["db"].expire_all()
    assert DebtService(c["db"]).repay_from_topup(c["wallet"], first) == 5000
    c["db"].commit()
    assert c["db"].execute(select(table).where(table.c.id.in_([r.id for r in before])).order_by(table.c.created_at)).all() == before
    assert debt.remaining_amount == 0 and c["wallet"].balance == 45000
    assert sorted(c["db"].scalars(select(DebtRepayment.amount))) == [5000, 5000]
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 4


def test_realtime_projection_uses_committed_net_balance_and_preserves_cart(debt_case, cabinet_factory, monkeypatch):
    c = debt_case
    c["debt"]()
    session = ShoppingSession(session_code=uuid4().hex, user_id=c["user"].id,
        cabinet_id=cabinet_factory().id, status=ShoppingSessionStatus.SHOPPING)
    c["db"].add(session)
    c["db"].flush()
    c["db"].add(SessionCart(session_id=session.id, source="pi_event", snapshot_version=3,
                           cart_version=3, subtotal=Decimal(60000)))
    c["db"].commit()
    observations = []
    def publish(service, user_id):
        projection = service.get(session.id)
        assert projection.wallet_balance == 40000 and projection.wallet_version == 2
        assert projection.cart_total == 60000 and projection.shortfall_amount == 20000
        assert projection.cart_version == 3
        record = service.db.scalars(select(IdempotencyKey)).one()
        assert record.status == IdempotencyKeyStatus.COMPLETED
        observations.append(projection)
    monkeypatch.setattr(SessionBalanceService, "publish_for_user_from_thread", publish)
    assert c["topup"](50000).status_code == 200
    assert len(observations) == 1
    assert c["topup"](50000).status_code == 200
    assert len(observations) == 1


def test_lost_response_after_commit_replays_without_repayment(debt_case, monkeypatch):
    c = debt_case
    debt = c["debt"]()
    def disconnect(*args):
        raise RuntimeError("connection lost after commit")
    monkeypatch.setattr(WalletService, "publish_balance", disconnect)
    with pytest.raises(RuntimeError, match="connection lost after commit"):
        c["topup"](50000)
    # Retry takes the stored-response path and never reaches publication again.
    assert c["topup"](50000).status_code == 200
    c["db"].expire_all()
    assert debt.remaining_amount == 0 and c["wallet"].balance == 40000
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 2


@pytest.mark.parametrize("stage", ["credit", "debit", "allocations", "commit"])
@pytest.mark.parametrize("enabled", [True, False])
def test_failure_rolls_back_every_effect_and_same_key_can_retry(debt_case, monkeypatch, stage, enabled):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    debt = c["debt"]()
    published = []
    monkeypatch.setattr(WalletService, "publish_balance", lambda self, user_id: published.append(user_id))
    if stage == "commit":
        def fail_before_commit(db):
            assert db.scalar(select(func.count()).select_from(WalletTransaction)) == 2
            assert db.scalar(select(func.count()).select_from(DebtRepayment)) == 1
            record = db.scalars(select(IdempotencyKey)).one()
            assert record.status == IdempotencyKeyStatus.COMPLETED and record.response_body
            raise RuntimeError("simulated crash")
        event.listen(Session, "before_commit", fail_before_commit)
    else:
        owner, method = (DebtService, "repay_from_topup") if stage == "allocations" else (
            WalletService, "credit_wallet" if stage == "credit" else "debit_wallet")
        original = getattr(owner, method)
        def fail_after_effect(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("simulated crash")
        monkeypatch.setattr(owner, method, fail_after_effect)
    try:
        with pytest.raises(RuntimeError, match="simulated crash"):
            c["topup"](50000)
    finally:
        if stage == "commit":
            event.remove(Session, "before_commit", fail_before_commit)
        else:
            monkeypatch.setattr(owner, method, original)
    c["db"].expire_all()
    assert c["wallet"].balance == 0 and debt.remaining_amount == 10000 and debt.status == DebtStatus.OPEN
    for model in (WalletTransaction, DebtRepayment, IdempotencyKey):
        assert c["db"].scalar(select(func.count()).select_from(model)) == 0
    assert not published
    assert c["topup"](50000).status_code == 200
    assert published == [c["user"].id]
    c["db"].expire_all()
    assert c["wallet"].balance == 40000 and debt.remaining_amount == 0
    ledger_chain(c["db"], c["wallet"].id)


@pytest.mark.parametrize("same_key", [False, True])
@pytest.mark.parametrize("http", [False, True])
@pytest.mark.parametrize("enabled", [True, False])
def test_concurrent_topups_are_serialized(debt_case, tmp_path, same_key, http, monkeypatch, enabled):
    c = debt_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    debt = c["debt"](25000)
    user_id, wallet_id, debt_id = c["user"].id, c["wallet"].id, debt.id
    engine = copy_test_database(c["db"], tmp_path / "concurrent.db")
    try:
        run_concurrent(engine, user_id, wallet_id, debt_id, same_key=same_key, http=http)
    finally:
        engine.dispose()


def run_concurrent(engine, user_id, wallet_id, debt_id, *, same_key, http):
    barrier = Barrier(4)
    def run(index):
        with Session(engine, expire_on_commit=False) as db:
            barrier.wait(timeout=10)
            key = f"{user_id}:shared" if same_key else f"{user_id}:topup-{index}"
            if http:
                user = db.get(User, user_id)
                path = f"/api/v1/wallets/users/{user_id}/topup"
                request = Request({"type": "http", "method": "POST", "path": path, "headers": []})
                result = topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(10000)), db, user, request, key)
                assert result.status_code == 200
                return result.body
            return WalletService(db).topup_wallet(user_id, Decimal(10000), idempotency_key=key)[1].id
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(run, range(4)))
    with Session(engine) as db:
        if same_key:
            assert len(set(responses)) == 1
        assert db.get(Wallet, wallet_id).balance == (0 if same_key else 15000)
        assert db.get(Debt, debt_id).remaining_amount == (15000 if same_key else 0)
        entries = ledger_chain(db, wallet_id)
        assert sum(e.transaction_type == WalletTransactionType.TOPUP for e in entries) == (1 if same_key else 4)
        allocations = list(db.scalars(select(DebtRepayment).where(DebtRepayment.debt_id == debt_id)))
        assert sum(a.amount for a in allocations) == (10000 if same_key else 25000)
        assert len({a.idempotency_key for a in allocations}) == len(allocations)
        records = list(db.scalars(select(IdempotencyKey).where(
            IdempotencyKey.request_path == f"/api/v1/wallets/users/{user_id}/topup")))
        assert len(records) == ((1 if same_key else 4) if http else 0)
        assert all(r.status == IdempotencyKeyStatus.COMPLETED for r in records)


@pytest.mark.parametrize("amount", [Decimal("0.5"), Decimal("NaN"), Decimal("Infinity"), 1.0, True, Decimal(-1), Decimal(2**63)])
def test_exact_vnd_conversion_rejects_invalid_money(amount):
    with pytest.raises(BusinessValidationError):
        whole_vnd(amount)


def test_enabled_service_requires_stable_key_and_rejects_amount_conflicts(debt_case):
    c = debt_case
    with pytest.raises(BusinessValidationError, match="stable idempotency"):
        WalletService(c["db"]).topup_wallet(c["user"].id, Decimal(5000))
    WalletService(c["db"]).topup_wallet(c["user"].id, Decimal(5000), idempotency_key="stable")
    with pytest.raises(ConflictError, match="different top-up amount"):
        WalletService(c["db"]).topup_wallet(c["user"].id, Decimal(6000), idempotency_key="stable")
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 1


def test_wallet_ledger_numeric_limit_cannot_overflow(debt_case):
    c = debt_case
    assert c["topup"](9999999999).status_code == 200
    assert c["topup"](1, "overflow").status_code == 400
    c["db"].expire_all()
    assert c["wallet"].balance == 9999999999
    assert len(ledger_chain(c["db"], c["wallet"].id)) == 1


def test_equal_or_backward_clock_ticks_do_not_break_reconciliation(debt_case, monkeypatch):
    c = debt_case
    c["debt"]()
    class FrozenClock:
        @staticmethod
        def now(tz):
            return NOW
    monkeypatch.setattr("app.services.wallet_service.datetime", FrozenClock)
    assert c["topup"](5000).status_code == 200
    assert c["topup"](10000, "second").status_code == 200
    c["db"].expire_all()
    entries = ledger_chain(c["db"], c["wallet"].id)
    assert len({e.created_at for e in entries}) == 4 and c["wallet"].balance == 5000


@pytest.mark.parametrize("invalid", ["wrong_owner", "wrong_session", "paid_order", "cancelled_order", "currency"])
def test_inconsistent_debt_is_not_collected(debt_case, user_factory, invalid):
    c = debt_case
    debt = c["debt"]()
    order = c["db"].get(Order, debt.order_id)
    if invalid == "wrong_owner":
        order.user_id = user_factory().id
    elif invalid == "wrong_session":
        debt.session_id = uuid4()  # In-memory legacy fixture; service must reject even with FK checks off.
    elif invalid == "paid_order":
        order.payment_status = OrderPaymentStatus.PAID
    elif invalid == "cancelled_order":
        order.status = OrderStatus.CANCELLED
    else:
        c["wallet"].currency = "USD"
    c["db"].commit()
    assert c["topup"](50000).status_code in {400, 409}
    c["db"].expire_all()
    assert debt.remaining_amount == 10000 and c["wallet"].balance == 0
    assert c["db"].scalar(select(func.count()).select_from(WalletTransaction)) == 0


@pytest.mark.parametrize("state,final_status", [("review_required", None), ("awaiting_events", None),
    ("finalizing", None), ("processing", None), ("pending_checkout", "REVIEW_REQUIRED"),
    ("pending_checkout", "AWAITING_EVENTS"), ("pending_checkout", "RETRYABLE_FAILURE")])
def test_unresolved_physical_reconciliation_cannot_be_charged(debt_case, cabinet_factory, state, final_status):
    c = debt_case
    session = ShoppingSession(session_code=uuid4().hex, user_id=c["user"].id,
        cabinet_id=cabinet_factory().id, status=ShoppingSessionStatus.PENDING_CHECKOUT,
        closed_at=NOW, checkout_state=state)
    c["db"].add(session)
    c["db"].commit()
    debt = c["debt"](session=session)
    if final_status:
        c["db"].add(SessionFinalization(session_id=session.id, final_event_id=uuid4().hex,
            status=final_status, payload_json={}))
        c["db"].commit()
    response = c["topup"](50000)
    assert response.status_code == 409
    c["db"].expire_all()
    assert debt.remaining_amount == 10000 and c["wallet"].balance == 0
    assert session.checkout_state == state and session.status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert c["db"].scalar(select(func.count()).select_from(DebtRepayment)) == 0


def test_postgresql_repayment_concurrency_replay_and_rollback(monkeypatch):
    import os
    from app.db.base import Base
    url = os.environ.get("DEBT_REPAYMENT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires an explicitly supplied empty disposable PostgreSQL database")
    parsed = make_url(url)
    assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("debt_repayment_test_")
    engine = create_engine(url)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    try:
        assert not inspect(engine).get_table_names(), "Use an empty disposable test database only"
        Base.metadata.create_all(engine)
        def seed(amount, status=DebtStatus.OPEN):
            with Session(engine, expire_on_commit=False) as db:
                user = User(email=f"{uuid4().hex}@example.com", full_name="PG debt test", password_hash="test")
                db.add(user)
                db.flush()
                wallet = Wallet(user_id=user.id)
                db.add(wallet)
                db.flush()
                order = Order(order_code=uuid4().hex, user_id=user.id, wallet_id=wallet.id,
                              status=OrderStatus.CONFIRMED, final_amount=Decimal(amount))
                db.add(order)
                db.flush()
                debt = Debt(user_id=user.id, order_id=order.id, original_amount=amount,
                            remaining_amount=amount, status=status,
                            written_off_at=NOW if status == DebtStatus.WRITTEN_OFF else None)
                db.add(debt)
                db.commit()
                return user.id, wallet.id, debt.id
        for enabled in (True, False):
            monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
            for same_key in (False, True):
                for http in (False, True):
                    ids = seed(25000)
                    run_concurrent(engine, *ids, same_key=same_key, http=http)
        user_id, wallet_id, debt_id = seed(10000, DebtStatus.WRITTEN_OFF)
        path = f"/api/v1/wallets/users/{user_id}/topup"
        request = Request({"type": "http", "method": "POST", "path": path, "headers": []})
        with Session(engine, expire_on_commit=False) as db:
            user = db.get(User, user_id)
            def crash(session):
                record = session.scalars(select(IdempotencyKey).where(IdempotencyKey.key == "pg-crash")).one()
                assert record.status == IdempotencyKeyStatus.COMPLETED
                assert session.get(Debt, debt_id).status == DebtStatus.PAID
                raise RuntimeError("crash before commit")
            event.listen(db, "before_commit", crash)
            with pytest.raises(RuntimeError, match="crash before commit"):
                topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(50000)), db, user, request, "pg-crash")
            event.remove(db, "before_commit", crash)
        with Session(engine) as db:
            assert db.get(Wallet, wallet_id).balance == 0 and db.get(Debt, debt_id).remaining_amount == 10000
            assert db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == "pg-crash")) is None
            assert not list(db.scalars(select(WalletTransaction).where(WalletTransaction.wallet_id == wallet_id)))
        with Session(engine, expire_on_commit=False) as db:
            user = db.get(User, user_id)
            first = topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(5000)), db, user, request, "pg-partial")
            assert db.get(Debt, debt_id).status == DebtStatus.PARTIALLY_PAID
            assert db.get(Debt, debt_id).written_off_at == NOW
        with Session(engine, expire_on_commit=False) as db:
            user = db.get(User, user_id)
            topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(50000)), db, user, request, "pg-crash")
            assert db.get(Debt, debt_id).status == DebtStatus.PAID
            assert db.get(Debt, debt_id).written_off_at == NOW
            replay = topup_endpoint(user_id, WalletTopUpRequest(amount=Decimal(5000)), db, user, request, "pg-partial")
            assert replay.body == first.body
            assert db.get(Wallet, wallet_id).balance == 45000
            assert len(ledger_chain(db, wallet_id)) == 4
    finally:
        engine.dispose()
