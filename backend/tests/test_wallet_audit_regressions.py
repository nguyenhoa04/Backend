"""Regression coverage for the eight wallet/recovery audit findings."""
import asyncio
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import settings
from app.models.cabinet_inventory import CabinetInventory
from app.models.order import Order, OrderStatus, OrderPaymentStatus
from app.models.product import Product
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.product import ProductCreateRequest, ProductUpdateRequest
from app.services.payment_service import PaymentService
from app.services.session_cart_realtime import SessionCartRealtimeService
from test_session_finalization import checkout_case
from test_wallet_balance_recovery import auth, prepare_unpaid, topup
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[2] / 'edge/pi_gateway/tests'))
from test_checkout import pipeline


@pytest.mark.parametrize('restart_pi', [False, True])
def test_simulated_pi_gate_releases_and_next_customer_unlocks(checkout_case, pipeline, user_factory, restart_pi, monkeypatch):
    import time
    import threading
    from dataclasses import replace
    import httpx
    from backend_client import BackendClient
    from models import ShelfInventory
    from shelf_vision import ShelfVisionState
    from test_checkout import make_controller, result, close_with_samples
    from app.core.security import create_access_token
    from app.models.wallet import Wallet
    c, p = checkout_case, pipeline
    # This API fixture shares one SQLite connection across request DB sessions.
    # Serialize its HTTP calls; dedicated concurrency tests use file databases
    # and separate connections. The Pi background poll still uses real APIs.
    api_lock = threading.RLock()
    original_request = c['client'].request
    def serialized_request(*args, **kwargs):
        with api_lock:
            return original_request(*args, **kwargs)
    monkeypatch.setattr(c['client'], 'request', serialized_request)
    settings.AUTO_PAY_ON_FINALIZE = True
    db = c['db_session']; c['wallet'].balance = Decimal(100); db.commit()
    p.session_id = str(c['session'].id)
    p.processor.start_session(p.session_id); p.checkout.begin(p.session_id, p.weights)
    p.backend._resolved_cabinet_id = str(c['cabinet'].id)
    p.backend._settings = replace(p.settings, cabinet_code=c['cabinet'].cabinet_code,
        device_code=c['cabinet'].device_code, device_key=c['headers']['X-Device-Key'])
    def forward(request):
        response = c['client'].request(request.method, request.url.path,
            content=request.content, headers={**dict(request.headers), **c['headers']})
        return httpx.Response(response.status_code, content=response.content)
    transport = httpx.MockTransport(forward)
    p.backend._client.close()
    p.backend._client = httpx.Client(transport=transport, base_url='http://backend/api/v1')
    p.processor.commit_reconciliation([result()])
    p.detector.reset({'shelf_1': 570, 'shelf_2': 452})
    p.backend.sync_pending_queue(lane='commerce')
    close_with_samples(p)
    final = p.checkout.advance(10.56)
    assert final['final_status'] == 'FAST_FINAL'
    p.backend.sync_pending_queue()  # Close proof is delivered on the lifecycle lane.
    p.backend.sync_pending_queue()
    first_ack = p.backend.session_final_ack(p.session_id)
    assert first_ack is not None, [(item.item_type, item.status, item.last_error, item.ack_response) for item in p.queue.list_all()]
    assert first_ack['ack_state'] == 'PAYMENT_FAILED'
    controller, commands = make_controller(p)
    controller._checkout = p.checkout
    controller.session.door_closed_at = __import__('models').utc_now()
    controller._hardware.door_state = 'closed'; controller._hardware.lock_state = 'locked'
    controller._maybe_finalize_session()
    assert controller.session is not None and controller.request_unlock() is False
    if restart_pi:
        # Same durable ledger/outbox, new process-facing client and coordinator.
        p.backend = BackendClient(p.backend._settings, queue=p.queue,
            client=httpx.Client(transport=transport, base_url='http://backend/api/v1'))
        controller, commands = make_controller(p)
        controller._sessions.clear()
        controller._recover_active_session()
        assert controller.session is not None
        controller._checkout.confirm_lock(door_closed=True)
        controller._hardware.door_state = 'closed'; controller._hardware.lock_state = 'locked'
    with api_lock:
        order = db.scalar(select(Order))
    assert topup(c, 90000, 'gate-topup').status_code == 200
    path = f'/api/v1/payments/orders/{order.id}/pay'
    for _ in range(2):
        assert c['client'].post(path, headers={**auth(c), 'Idempotency-Key': 'gate-payment'}, json={}).status_code == 200
    # Wake asynchronous settlement refresh without blocking UART polling.
    p.backend._settlement_last_poll.clear()
    deadline = time.monotonic() + 3
    while p.backend.session_final_ack(p.session_id)['ack_state'] != 'COMPLETED' and time.monotonic() < deadline:
        time.sleep(.01)
    assert p.backend.session_final_ack(p.session_id)['ack_state'] == 'COMPLETED'
    controller._maybe_finalize_session()
    assert controller.session is None
    next_user = user_factory()
    db.add(Wallet(user_id=next_user.id, balance=Decimal(50000), currency='VND')); db.commit()
    authorized = c['client'].post('/api/v1/sessions/request-unlock',
        headers={'Authorization': f'Bearer {create_access_token(str(next_user.id))}'},
        json={'cabinet_code': c['cabinet'].cabinet_code})
    assert authorized.status_code == 201, authorized.text
    pending = p.backend.get_pending_unlock()
    assert pending and pending.session_id == authorized.json()['session_id']
    # Simulate a valid durable baseline captured for the next customer's session;
    # the existing recovered-baseline admission path and UART command stay intact.
    baseline = {shelf: ShelfInventory(shelf, counts, {sku: .99 for sku in counts}, 1)
        for shelf, counts in {'shelf_1': {'milo_180ml': 3}, 'shelf_2': {'th_true_milk_110ml': 4}}.items()}
    p.vision._state = ShelfVisionState(pending.session_id, baseline=baseline, current=dict(baseline), status='active')
    p.vision._persist()
    controller._start_session_from_pending(pending)
    assert 'UNLOCK' in commands and controller.session.session_id == pending.session_id
    db.expire_all()
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))) == 1
    assert db.get(SessionFinalization, c['session'].id).status == 'PAYMENT_FAILED'
    p.backend._client.close()


def test_paid_retry_exposes_current_ack_without_rewriting_history(checkout_case):
    c = checkout_case
    order_id = prepare_unpaid(c)
    db = c['db_session']
    historical = dict(db.get(SessionFinalization, c['session'].id).response_json)
    assert topup(c, 20000, 'settle-topup').status_code == 200
    result = c['client'].post(f'/api/v1/payments/orders/{order_id}/pay',
        headers={**auth(c), 'Idempotency-Key': 'settle-existing'}, json={})
    assert result.status_code == 200, result.text
    assert c['final']().json()['ack_state'] == 'COMPLETED'
    current = c['client'].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c['headers'])
    assert current.status_code == 200 and current.json()['ack_state'] == 'COMPLETED'
    db.expire_all()
    assert db.get(SessionFinalization, c['session'].id).response_json == historical
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction).where(
        WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)))) == 1


@pytest.mark.parametrize('payment_status', [OrderPaymentStatus.PAID, OrderPaymentStatus.REFUNDED])
def test_settlement_ack_requires_a_matching_committed_purchase(checkout_case, payment_status):
    c = checkout_case; order_id = prepare_unpaid(c); db = c['db_session']
    order = db.get(Order, order_id)
    order.payment_status = payment_status
    session = db.get(ShoppingSession, c['session'].id)
    session.status = ShoppingSessionStatus.COMPLETED
    db.commit()
    response = c['client'].get(f"/api/v1/sessions/{session.id}/session-final", headers=c['headers'])
    assert response.status_code == 200 and response.json()['ack_state'] != 'COMPLETED'


def test_verified_refund_after_successful_retry_still_releases_settlement_gate(checkout_case):
    c = checkout_case; order_id = prepare_unpaid(c)
    assert topup(c, 20000, 'refund-topup').status_code == 200
    PaymentService(c['db_session']).complete_wallet_payment(order_id, idempotency_key='refund-payment')
    PaymentService(c['db_session']).refund_order_payment(order_id, idempotency_key='settled-refund')
    response = c['client'].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c['headers'])
    assert response.json()['ack_state'] == 'COMPLETED'
    assert response.json()['payment_status'] == 'refunded'


def test_legacy_completed_debt_never_charges_an_incomplete_confirmed_group(checkout_case):
    from app.models.device_event import DeviceEvent, DeviceEventType
    c = checkout_case; order_id = prepare_unpaid(c); db = c['db_session']
    event = db.scalar(select(DeviceEvent).where(DeviceEvent.session_id == c['session'].id,
        DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION))
    event.payload_json = {**event.payload_json, 'interaction_group_id': 'incomplete',
        'evidence': {'bundle_items': {'milo_180ml': 1, 'th_true_milk_110ml': 1}}}
    db.get(ShoppingSession, c['session'].id).status = ShoppingSessionStatus.COMPLETED
    c['wallet'].balance = Decimal(50000); db.commit()
    response = c['client'].post(f'/api/v1/payments/orders/{order_id}/pay',
        headers={**auth(c), 'Idempotency-Key': 'incomplete-legacy-payment'}, json={})
    assert response.status_code == 409
    assert not list(db.scalars(select(WalletTransaction)))
    assert c['wallet'].balance == 50000


def test_legacy_returned_cart_can_close_without_a_payment(checkout_case):
    c = checkout_case
    assert c['product']().status_code == 201
    assert c['event']('product_interaction', {'event_id': 'returned', 'interaction_sequence': 2,
        'status': 'CONFIRMED', 'action': 'RETURN', 'sku_id': 'milo_180ml', 'quantity': 1}, 'returned').status_code == 201
    assert c['event']('door_closed', {'empty_cart': True, 'uncertain_events': 0}, 'empty-close').status_code == 201
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.COMPLETED
    assert not list(c['db_session'].scalars(select(WalletTransaction)))


@pytest.mark.parametrize('uncertain', [0, 2])
def test_legacy_empty_flag_cannot_complete_confirmed_nonempty_cart(checkout_case, uncertain):
    c = checkout_case
    c['wallet'].balance = Decimal(100); c['db_session'].commit()
    assert c['product']().status_code == 201
    response = c['event']('door_closed', {'empty_cart': True, 'uncertain_events': uncertain}, 'legacy-close')
    assert response.status_code == 201
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert not list(c['db_session'].scalars(select(WalletTransaction)))


def test_stock_failure_retries_immutable_final_without_duplicate_effects(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c['product']().status_code == 201; c['close']()
    db = c['db_session']
    stock = db.scalar(select(CabinetInventory).where(CabinetInventory.sku == 'milo_180ml'))
    stock.quantity = 0; db.commit()
    failed = c['final']()
    assert failed.status_code == 202 and failed.json()['ack_state'] == 'RETRYABLE_FAILURE'
    assert failed.json()['order_id'] is None
    stock.quantity = 10; db.commit()
    assert c['final']().json()['ack_state'] == 'COMPLETED'
    assert c['final']().json()['ack_state'] == 'COMPLETED'
    db.expire_all()
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction)))) == 1
    assert stock.quantity == 9


def test_legacy_pre_order_failure_is_advertised_as_recoverable(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    c['product'](); c['close'](); db = c['db_session']
    stock = db.scalar(select(CabinetInventory).where(CabinetInventory.sku == 'milo_180ml'))
    stock.quantity = 0; db.commit()
    assert c['final']().json()['ack_state'] == 'RETRYABLE_FAILURE'
    record = db.get(SessionFinalization, c['session'].id)
    record.status = 'PAYMENT_FAILED'
    record.response_json = {**record.response_json, 'ack_state': 'PAYMENT_FAILED'}
    historical = dict(record.response_json); db.commit()
    response = c['client'].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c['headers'])
    assert response.json()['ack_state'] == 'RETRYABLE_FAILURE'
    db.expire_all(); assert record.response_json == historical
    stock.quantity = 10; db.commit()
    assert c['final']().json()['ack_state'] == 'COMPLETED'
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction)))) == 1
    db.refresh(record)
    assert any(item['status'] == 'PAYMENT_FAILED' for item in record.response_json['failure_history'])


def test_completed_legacy_debt_can_be_settled_without_recreating_order(checkout_case):
    c = checkout_case; db = c['db_session']
    order = Order(order_code='LEGACY-DEBT', user_id=c['user'].id, status=OrderStatus.COMPLETED,
        payment_status=OrderPaymentStatus.UNPAID, subtotal_amount=12000,
        final_amount=12000, discount_amount=0, currency='VND')
    db.add(order); db.commit()
    PaymentService(db).complete_wallet_payment(order.id, idempotency_key='legacy-debt')
    PaymentService(db).complete_wallet_payment(order.id, idempotency_key='legacy-debt')
    assert order.payment_status == OrderPaymentStatus.PAID and c['wallet'].balance == 88000


def test_timeout_closes_socket_and_removes_subscription():
    class SlowSocket:
        closed = False
        async def send_json(self, event):
            await asyncio.sleep(.30)
        async def close(self, **kwargs):
            self.closed = True
    async def run():
        hub = SessionCartRealtimeService(); socket = SlowSocket(); session_id = uuid4()
        await hub.subscribe(session_id, socket, include_balance=True)
        await hub._broadcast_event(session_id, {'type': 'session.balance'}, balance_only=True)
        assert socket.closed
        assert session_id not in hub._connections
    asyncio.run(run())


@pytest.mark.parametrize('schema,body', [
    (ProductCreateRequest, {'sku': 'fraction', 'name': 'Fraction', 'unit_price': '12000.50'}),
    (ProductUpdateRequest, {'unit_price': '12000.50'}),
])
def test_fractional_product_prices_are_rejected(schema, body):
    with pytest.raises(ValidationError, match='whole'):
        schema.model_validate(body)


def test_fractional_legacy_catalog_is_reported_without_truncation_or_charge(checkout_case):
    c = checkout_case; db = c['db_session']
    product = db.scalar(select(Product).where(Product.sku == 'milo_180ml'))
    product.unit_price = Decimal('12000.50'); db.commit()
    response = c['product']()
    assert response.status_code == 400 and 'fractional' in response.text.lower()
    db.expire_all()
    assert product.unit_price == Decimal('12000.50')
    assert not list(db.scalars(select(WalletTransaction)))


def test_admin_legacy_debt_repair_is_audited_and_does_not_charge(checkout_case, user_factory):
    from app.models.user import UserRole
    from app.models.idempotency_key import IdempotencyKey
    c = checkout_case; order_id = prepare_unpaid(c); db = c['db_session']
    session = db.get(ShoppingSession, c['session'].id)
    session.status = ShoppingSessionStatus.FAILED; db.commit()
    path = f'/api/v1/payments/orders/{order_id}/repair-for-settlement'
    assert c['client'].post(path, headers={**auth(c), 'Idempotency-Key': 'forbidden-repair'},
        json={'reason': 'Verified legacy state inconsistency'}).status_code == 403
    admin = user_factory(role=UserRole.ADMIN)
    from app.core.security import create_access_token
    headers = {'Authorization': f'Bearer {create_access_token(str(admin.id))}', 'Idempotency-Key': 'repair-debt'}
    assert c['client'].post(path, headers=headers, json={'reason': 'Verified legacy state inconsistency'}).status_code == 409
    assert c['client'].post('/api/v1/device-telemetry/hardware-status', headers=c['headers'],
        json={'session_id': str(session.id), 'door_state': 'closed', 'lock_state': 'locked', 'is_online': True}).status_code == 200
    result = c['client'].post(path, headers=headers, json={'reason': 'Verified legacy state inconsistency'})
    assert result.status_code == 200, result.text
    assert result.json()['previous_session_status'] == 'failed'
    assert c['client'].post(path, headers=headers, json={'reason': 'Verified legacy state inconsistency'}).json() == result.json()
    db.expire_all()
    assert db.scalar(select(IdempotencyKey).where(IdempotencyKey.key == 'repair-debt')).response_body['actor_id'] == str(admin.id)
    assert db.get(ShoppingSession, session.id).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert db.get(Order, order_id).payment_status == OrderPaymentStatus.UNPAID
    assert not list(db.scalars(select(WalletTransaction)))
    assert topup(c, 20000, 'repaired-topup').status_code == 200
    assert c['client'].post(f'/api/v1/payments/orders/{order_id}/pay',
        headers={**auth(c), 'Idempotency-Key': 'repaired-payment'}, json={}).status_code == 200


def test_admin_repair_never_bypasses_review_required(checkout_case, user_factory):
    from app.models.user import UserRole
    from app.core.security import create_access_token
    c = checkout_case; order_id = prepare_unpaid(c); db = c['db_session']
    db.get(SessionFinalization, c['session'].id).status = 'REVIEW_REQUIRED'; db.commit()
    admin = user_factory(role=UserRole.ADMIN)
    result = c['client'].post(f'/api/v1/payments/orders/{order_id}/repair-for-settlement',
        headers={'Authorization': f'Bearer {create_access_token(str(admin.id))}', 'Idempotency-Key': 'review-repair'},
        json={'reason': 'Administrative repair must not bypass review'})
    assert result.status_code == 409
    assert not list(db.scalars(select(WalletTransaction)))
