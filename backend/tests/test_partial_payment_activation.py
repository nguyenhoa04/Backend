"""Existing settlement enabled only in isolated test DBs with TEST-ONLY terms."""
from decimal import Decimal

import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError
from app.core.security import create_access_token
from app.models.cabinet_inventory import CabinetInventory
from app.models.debt import Debt
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order, OrderPaymentStatus
from app.models.payment_attempt import PaymentAttempt
from app.models.product import Product
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.shopping_session_service import ShoppingSessionService
from app.services.session_settlement_service import SessionSettlementService
from test_session_finalization import checkout_case
from terms_fixtures import accept_test_terms


@pytest.fixture
def verified_checkout(checkout_case, monkeypatch):
    c = checkout_case
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', True)
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    accept_test_terms(c['db_session'], c['user'].id)
    product = c['db_session'].scalar(select(Product).where(Product.sku == 'milo_180ml'))
    product.unit_price = Decimal(13000)
    stock = c['db_session'].scalar(select(CabinetInventory).where(
        CabinetInventory.cabinet_id == c['cabinet'].id, CabinetInventory.sku == product.sku))
    stock.unit_price = Decimal(13000)
    c['db_session'].commit()
    pickup = c['product'](quantity=4)
    assert pickup.status_code == 201, pickup.text
    pickup = c['product'](2, 'interaction-2', quantity=1)
    assert pickup.status_code == 201, pickup.text
    c['close']()
    c['assertion'] = c['body'](['interaction-1', 'interaction-2'], version=2, quantity=5)
    return c


def assert_result(c, response, *, charged, debt, balance):
    assert response.status_code == 200, response.text
    ack = response.json()
    assert ack['ack_state'] == 'COMPLETED'
    assert ack['settlement_state'] == ('SETTLED_WITH_DEBT' if debt else 'FULLY_PAID')
    assert (ack['total'], ack['charged'], ack['debt_original'], ack['debt_remaining']) == (65000, charged, debt, debt)
    assert ack['wallet_balance_after'] == balance
    assert ack['payment_status'] == ('partially_paid' if charged and debt else 'unpaid' if debt else 'paid')
    db = c['db_session']; db.expire_all()
    assert db.get(Wallet, c['wallet'].id).balance == balance
    assert db.get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.COMPLETED
    assert db.scalar(select(func.count()).select_from(Order)) == 1
    assert db.scalar(select(func.count()).select_from(Debt)) == bool(debt)
    assert db.scalar(select(func.count()).select_from(InventoryMovement)) == 1
    debits = list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))
    assert sum(row.amount for row in debits) == charged
    assert len(debits) == bool(charged)


@pytest.mark.parametrize('initial,charged,debt,balance', [(100000,65000,0,35000), (50000,50000,15000,0), (0,0,65000,0)])
def test_exact_65000_checkout_and_duplicate_replays(verified_checkout, initial, charged, debt, balance):
    c = verified_checkout
    c['wallet'].balance = Decimal(initial); c['db_session'].commit()
    first = c['final'](c['assertion'])
    assert_result(c, first, charged=charged, debt=debt, balance=balance)
    for _ in range(3):
        replay = c['final'](c['assertion'])
        assert replay.json() == first.json()
        assert_result(c, replay, charged=charged, debt=debt, balance=balance)


@pytest.mark.parametrize('origin', ['payment_required', 'payment_failed'])
@pytest.mark.parametrize('initial', [0, 50000, 100000])
def test_restart_recovery_resumes_only_original_verified_order(verified_checkout, monkeypatch, origin, initial):
    c = verified_checkout
    c['wallet'].balance = Decimal(50000); c['db_session'].commit()
    if origin == 'payment_required': monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', False)
    else: monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', False)
    waiting = c['final'](c['assertion'])
    assert waiting.json()['ack_state'] == origin.upper()
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', True)
    c['db_session'].expire_all()
    c['db_session'].get(Wallet, c['wallet'].id).balance = Decimal(initial)
    c['db_session'].commit()
    # GET is read-only: advertise an authenticated immutable replay, never charge.
    ack = c['client'].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c['headers']).json()
    assert ack['settlement_retryable'] is True
    assert c['db_session'].scalar(select(func.count()).select_from(WalletTransaction)) == 0
    # Fresh Session/service discards all process-local objects, as on restart.
    with Session(c['db_session'].get_bind(), expire_on_commit=False) as fresh:
        order = fresh.scalar(select(Order).where(Order.session_id == c['session'].id))
        result_order, result_session = ShoppingSessionService(fresh).resume_committed_finalize(order)
        assert result_session.status == ShoppingSessionStatus.COMPLETED
        assert result_order.payment_status == (OrderPaymentStatus.PAID if initial >= 65000 else
            OrderPaymentStatus.PARTIALLY_PAID if initial else OrderPaymentStatus.UNPAID)
    final = c['final'](c['assertion'])
    assert_result(c, final, charged=min(initial,65000), debt=max(65000-initial,0), balance=max(initial-65000,0))
    attempts = list(c['db_session'].scalars(select(PaymentAttempt)))
    if origin == 'payment_failed':
        assert len([a for a in attempts if a.status.value == 'failed']) == 1
        assert final.json()['failure_history'][0]['status'] == 'PAYMENT_FAILED'
    for _ in range(2): assert c['final'](c['assertion']).json() == final.json()


@pytest.mark.parametrize('failure', ['review', 'missing_close', 'changed_order', 'unapproved_terms'])
def test_recovery_rechecks_physical_proof_and_consent_before_any_money(verified_checkout, monkeypatch, failure):
    c = verified_checkout
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', False)
    assert c['final'](c['assertion']).json()['ack_state'] == 'PAYMENT_REQUIRED'
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    db = c['db_session']; db.expire_all()
    final = db.get(SessionFinalization, c['session'].id)
    if failure == 'review':
        final.status = 'REVIEW_REQUIRED'
        db.get(ShoppingSession, c['session'].id).checkout_state = 'review_required'
    elif failure == 'missing_close': db.get(ShoppingSession, c['session'].id).closed_at = None
    elif failure == 'changed_order': db.scalar(select(Order)).final_amount = Decimal(64000)
    else:
        from app.services.terms_acceptance_service import TermsAcceptanceService
        monkeypatch.setattr(TermsAcceptanceService, 'get_current', lambda *_: None)
    db.commit()
    response = c['final'](c['assertion'])
    assert response.json()['ack_state'] != 'COMPLETED'
    db.expire_all()
    assert db.get(Wallet, c['wallet'].id).balance == 100000
    assert db.scalar(select(func.count()).select_from(Debt)) == 0
    assert db.scalar(select(func.count()).select_from(WalletTransaction)) == 0


def test_partial_checkout_blocks_unlock_until_fifo_repayment_and_minimum_balance(verified_checkout):
    c = verified_checkout
    c['wallet'].balance = Decimal(50000); c['db_session'].commit()
    assert_result(c, c['final'](c['assertion']), charged=50000, debt=15000, balance=0)
    headers = {'Authorization': 'Bearer '+create_access_token(str(c['user'].id))}
    def unlock():
        return c['client'].post('/api/v1/sessions/request-unlock', headers=headers,
            json={'cabinet_code': c['cabinet'].cabinet_code})
    def topup(amount, key):
        return c['client'].post(f"/api/v1/wallets/users/{c['user'].id}/topup",
            headers={**headers, 'Idempotency-Key':key}, json={'amount':str(amount)})
    assert unlock().status_code == 409
    first = topup(5000, 'partial-repayment')
    assert first.status_code == 200
    assert topup(5000, 'partial-repayment').json() == first.json()
    assert unlock().status_code == 409
    assert topup(10000, 'pay-debt-only').status_code == 200
    assert unlock().status_code == 409  # Debt zero, wallet still below minimum.
    assert topup(50000, 'fund-next-session').status_code == 200
    assert unlock().status_code == 201


@pytest.mark.parametrize('expected_failure', [False, True])
def test_recovery_failure_rolls_back_capture_debt_and_session_together(verified_checkout, monkeypatch, expected_failure):
    c = verified_checkout
    c['wallet'].balance = Decimal(50000)
    c['db_session'].commit()
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', False)
    assert c['final'](c['assertion']).json()['ack_state'] == 'PAYMENT_REQUIRED'
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    original = SessionSettlementService.settle_verified_order

    def interrupted(*args, **kwargs):
        original(*args, **kwargs)
        if expected_failure:
            raise ConflictError('simulated business failure before final commit')
        raise RuntimeError('simulated interruption before final commit')

    with monkeypatch.context() as patch:
        patch.setattr(SessionSettlementService, 'settle_verified_order', interrupted)
        if expected_failure:
            assert c['final'](c['assertion']).json()['ack_state'] == 'PAYMENT_REQUIRED'
        else:
            with pytest.raises(RuntimeError, match='simulated interruption'):
                c['final'](c['assertion'])
    db = c['db_session']
    db.expire_all()
    assert db.get(Wallet, c['wallet'].id).balance == 50000
    assert db.get(SessionFinalization, c['session'].id).status == 'PAYMENT_REQUIRED'
    assert db.get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert db.scalar(select(Order)).payment_status == OrderPaymentStatus.UNPAID
    assert db.scalar(select(func.count()).select_from(Debt)) == 0
    assert db.scalar(select(func.count()).select_from(WalletTransaction)) == 0
    assert db.scalar(select(func.count()).select_from(PaymentAttempt)) == 0
    assert_result(c, c['final'](c['assertion']), charged=50000, debt=15000, balance=0)


def test_concurrent_restart_recovery_captures_once(verified_checkout, monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from test_wallet_balance_guard import copy_test_database
    c = verified_checkout
    c['wallet'].balance = Decimal(50000)
    c['db_session'].commit()
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', False)
    assert c['final'](c['assertion']).json()['ack_state'] == 'PAYMENT_REQUIRED'
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    engine = copy_test_database(c['db_session'], tmp_path / 'concurrent-recovery.db')
    session_id = c['session'].id
    barrier = Barrier(4)

    def recover(_):
        with Session(engine, expire_on_commit=False) as db:
            order = db.scalar(select(Order).where(Order.session_id == session_id))
            barrier.wait(timeout=10)
            order, session = ShoppingSessionService(db).resume_committed_finalize(order)
            return order.payment_status, session.status

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(recover, range(4)))
        assert results == [(OrderPaymentStatus.PARTIALLY_PAID, ShoppingSessionStatus.COMPLETED)] * 4
        with Session(engine) as db:
            assert db.scalar(select(Wallet)).balance == 0
            assert db.scalar(select(func.count()).select_from(Debt)) == 1
            assert db.scalar(select(Debt)).remaining_amount == 15000
            assert db.scalar(select(func.count()).select_from(PaymentAttempt)) == 1
            assert db.scalar(select(func.count()).select_from(InventoryMovement)) == 1
            purchases = list(db.scalars(select(WalletTransaction).where(
                WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))
            assert len(purchases) == 1
            assert purchases[0].amount == 50000
    finally:
        engine.dispose()
