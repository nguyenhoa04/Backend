from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4
from concurrent.futures import ThreadPoolExecutor
import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, func, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import UnlockValidationError
from app.models.base import Base
from app.models.debt import Debt
from app.models.device_event import DeviceEvent
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.product import Product
from app.models.session_reset import SessionReset
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.user import UserRole
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.session_reset import ResetSessionRequest
from app.services.session_reset_guard import ensure_session_not_reset
from app.services.session_reset_service import SessionResetService
from test_loadcell_flow import seed_demo_inventory


@pytest.fixture
def reset_case(client, cabinet_factory, user_factory, device_headers_for_cabinet, auth_headers_for_user, db_session, monkeypatch):
    monkeypatch.setattr(settings, 'ACADEMIC_DEMO_MODE', False)
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', False)
    monkeypatch.setattr(settings, 'ADMIN_SESSION_HARD_DELETE_ENABLED', False)
    cabinet = cabinet_factory()
    customer = user_factory()
    admin = user_factory(role=UserRole.ADMIN)
    session = ShoppingSession(session_code='RESET-TEST', user_id=customer.id,
        cabinet_id=cabinet.id, status=ShoppingSessionStatus.PENDING_CHECKOUT)
    wallet = Wallet(user_id=customer.id, currency='VND', balance=Decimal('50000'))
    db_session.add_all([session, wallet]); db_session.commit()
    headers = device_headers_for_cabinet(cabinet)
    admin_headers = auth_headers_for_user(admin)
    customer_headers = auth_headers_for_user(customer)
    url = f'/api/v1/admin/sessions/{session.id}/reset'
    body = {'reason': 'TEST ONLY: stuck checkout recovery', 'confirm_session_code': session.session_code}
    def hardware(**changes):
        data = {'session_id': str(session.id), 'device_timestamp': datetime.now(timezone.utc).isoformat(),
                'door_state': 'closed', 'lock_state': 'locked', 'relay_state': 'off', 'is_online': True}
        data.update(changes)
        return client.post('/api/v1/device-telemetry/hardware-status', headers=headers, json=data)
    assert hardware().status_code == 200
    def start():
        return client.post(url, headers=admin_headers, json=body)
    def ack(operation, **changes):
        data = {'session_id': str(session.id), 'outcome': 'COMPLETED', 'door_state': 'closed',
            'lock_state': 'locked', 'is_online': True, 'observed_at': datetime.now(timezone.utc).isoformat(),
            'active_session_id': None, 'cleanup_receipt': {'operation_id': operation['operation_id'],
                'session_id': str(session.id), 'complete': True, 'stores': [{'store_index': 0, 'counts': {'fusion_event_ledger': 2}}]}}
        data.update(changes)
        return client.post(f"/api/v1/device/reset-commands/{operation['operation_id']}/ack", headers=headers, json=data)
    return locals()


def test_admin_reset_waits_for_device_ack_preserves_audit_and_allows_fresh_qr(reset_case):
    c = reset_case
    created = c['start'](); assert created.status_code == 202, created.text
    operation = created.json()
    assert operation['state'] == 'RESET_PENDING' and operation['acknowledged_at'] is None
    assert c['client'].get('/api/v1/device/reset-commands', headers=c['headers']).json()['commands'][0]['operation_id'] == operation['operation_id']
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.RESET_PENDING
    rejected = c['client'].post('/api/v1/sessions/request-unlock', headers=c['customer_headers'], json={'cabinet_code': c['cabinet'].cabinet_code})
    assert rejected.status_code == 409
    done = c['ack'](operation); assert done.status_code == 200, done.text
    assert done.json()['state'] == 'COMPLETED'
    c['db_session'].expire_all()
    old = c['db_session'].get(ShoppingSession, c['session'].id)
    assert old.status == ShoppingSessionStatus.CANCELLED and operation['operation_id'] in old.cancel_reason
    assert c['db_session'].query(SessionReset).count() == 1
    assert c['db_session'].query(DeviceTelemetryRaw).count() == 1
    fresh = c['client'].post('/api/v1/sessions/request-unlock', headers=c['customer_headers'], json={'cabinet_code': c['cabinet'].cabinet_code})
    assert fresh.status_code == 201, fresh.text
    assert fresh.json()['session_id'] != str(old.id)
    assert c['db_session'].get(Wallet, c['wallet'].id).balance == Decimal('50000')


@pytest.mark.parametrize('state', ['shopping', 'authorized', 'unlocked', 'pending_checkout', 'failed'])
def test_reset_supports_stuck_lifecycle_states_but_never_opens_hardware(reset_case, state):
    c = reset_case
    c['session'].status = ShoppingSessionStatus(state); c['db_session'].commit()
    result = c['start'](); assert result.status_code == 202, result.text
    assert result.json()['state'] == 'RESET_PENDING'


@pytest.mark.parametrize('change', [
    {'door_state': 'open'}, {'lock_state': 'unlocked'}, {'relay_state': 'on'}, {'is_online': False},
    {'device_timestamp': (datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()},
])
def test_open_unlocked_offline_or_stale_hardware_queues_intent_but_never_completes_without_safe_ack(reset_case, change):
    c = reset_case; assert c['hardware'](**change).status_code == 200
    response = c['start']()
    assert response.status_code == 202 and response.json()['state'] == 'RESET_PENDING'
    assert response.json()['automatic_retry'] is True and response.json()['gateway_error']
    assert c['db_session'].query(SessionReset).count() == 1
    c['db_session'].expire_all()
    assert c['session'].status == ShoppingSessionStatus.RESET_PENDING
    assert c['session'].status != ShoppingSessionStatus.COMPLETED
    # An unsafe/missing hardware ACK still cannot end the operation.
    assert c['ack'](response.json(), is_online=False).status_code == 409
    assert c['client'].get('/api/v1/device/reset-commands',headers=c['headers']).json()['commands'][0]['operation_id'] == response.json()['operation_id']
    assert c['db_session'].query(Order).count() == 0
    assert c['db_session'].query(WalletTransaction).count() == 0


def test_delayed_closed_packet_cannot_hide_newer_physical_open(reset_case):
    c = reset_case
    observed = datetime.now(timezone.utc)
    assert c['hardware'](door_state='open', device_timestamp=observed.isoformat()).status_code == 200
    assert c['hardware'](device_timestamp=(observed-timedelta(seconds=1)).isoformat()).status_code == 200
    result = c['start']()
    assert result.status_code == 202 and result.json()['state'] == 'RESET_PENDING'
    assert result.json()['gateway_error'] and result.json()['automatic_retry']
    assert c['db_session'].query(SessionReset).count() == 1


def test_ack_rejects_newer_unsafe_observation_even_if_older_closed_arrives_last(reset_case):
    c = reset_case; operation = c['start']().json()
    observed = datetime.now(timezone.utc)
    for door, device_at in [('open', observed+timedelta(milliseconds=100)), ('closed', observed-timedelta(seconds=1))]:
        c['db_session'].add(DeviceTelemetryRaw(cabinet_id=c['cabinet'].id, sensor_type='hardware_status',
            occurred_at_device=device_at, received_at_backend=datetime.now(timezone.utc),
            payload_json={'door_state':door,'lock_state':'locked','is_online':True}))
        c['db_session'].commit()
    result = c['ack'](operation, observed_at=observed.isoformat())
    assert result.status_code == 409 and result.json()['error']['code'] == 'RESET_HARDWARE_UNSAFE'
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, c['session'].id).status == ShoppingSessionStatus.RESET_PENDING


def test_offline_gateway_duplicate_requests_and_retryable_ack_never_false_success(reset_case):
    c = reset_case; operation = c['start']().json()
    for _ in range(3):
        response = c['start']()
        assert response.json()['operation_id'] == operation['operation_id']
        assert response.json()['state'] == 'RESET_PENDING'
    failed = c['ack'](operation, outcome='RETRYABLE_FAILURE', error='Pi store busy')
    assert failed.json()['state'] == 'RESET_PENDING' and failed.json()['gateway_error'] == 'Pi store busy'
    assert c['ack'](operation, door_state='open').status_code == 409
    assert c['ack'](operation, active_session_id=str(c['session'].id)).status_code == 409
    assert c['ack'](operation).json()['state'] == 'COMPLETED'
    assert c['ack'](operation).json()['state'] == 'COMPLETED'
    assert c['start']().json()['state'] == 'COMPLETED'


def test_admin_auth_cabinet_binding_and_confirmation_are_mandatory(reset_case, user_factory, auth_headers_for_user, cabinet_factory, device_headers_for_cabinet):
    c = reset_case
    assert c['client'].post(c['url'], json=c['body']).status_code == 401
    for role in [UserRole.CUSTOMER, UserRole.OPERATOR]:
        assert c['client'].post(c['url'], json=c['body'], headers=auth_headers_for_user(user_factory(role=role))).status_code == 403
    assert c['client'].post(c['url'], headers=c['admin_headers'], json={**c['body'], 'confirm_session_code': 'WRONG'}).status_code == 409
    operation = c['start']().json()
    other_headers = device_headers_for_cabinet(cabinet_factory())
    assert c['client'].get('/api/v1/device/reset-commands', headers=other_headers).json()['commands'] == []
    result = c['client'].post(f"/api/v1/device/reset-commands/{operation['operation_id']}/ack", headers=other_headers,
        json={'session_id': str(c['session'].id), 'outcome': 'RETRYABLE_FAILURE'})
    assert result.status_code == 404
    assert c['client'].get('/api/v1/device/reset-commands', headers={'X-Device-Key': settings.PI_SHARED_API_KEY}).status_code == 401
    assert c['client'].get('/api/v1/admin/sessions', headers=c['customer_headers']).status_code == 403


@pytest.mark.parametrize('phase', ['pending', 'completed'])
def test_late_events_telemetry_legacy_finalize_and_session_final_are_fenced(reset_case, phase):
    c = reset_case
    # An already-acknowledged idempotency key must also be fenced on replay.
    event = {'session_id': str(c['session'].id), 'cabinet_id': str(c['cabinet'].id),
        'device_code': c['cabinet'].device_code, 'device_type': 'raspberry_pi', 'event_type': 'device_online', 'correlation_id': 'reset-late'}
    event_headers = {**c['headers'], 'Idempotency-Key': 'reset-late'}
    assert c['client'].post('/api/v1/device-events', headers=event_headers, json=event).status_code == 201
    operation = c['start']().json()
    if phase == 'completed': assert c['ack'](operation).status_code == 200
    responses = [
        c['client'].post('/api/v1/device-events', headers=event_headers, json=event),
        c['client'].post('/api/v1/device-telemetry/temp-cart', headers=c['headers'], json={'session_id': str(c['session'].id), 'snapshot_version': 'old', 'items': [], 'total_quantity': 0, 'subtotal': 0}),
        c['hardware'](),
        c['client'].post(f"/api/v1/sessions/{c['session'].id}/finalize-cart", headers=c['headers'], json={'items': [{'sku': 'milo_180ml', 'quantity': 1}]}),
        c['client'].post(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c['headers'], json={
            'session_id': str(c['session'].id), 'final_event_id': f"{c['session'].id}:final", 'final_status': 'REVIEW_REQUIRED',
            'reconcile_status': 'REVIEW_REQUIRED', 'cart_version': 0, 'last_interaction_sequence': 0,
            'interaction_event_ids': [], 'final_items': [], 'expected_weight_per_shelf': {}, 'actual_final_weight_per_shelf': {},
            'lock_confirmed': True, 'door_closed_at_unix_ms': 1234, 'suspicious_shelves': [], 'abnormal_events': [], 'reasons': ['test']})]
    for response in responses:
        assert response.status_code == 409, response.text
        assert response.json()['error']['code'] == 'SESSION_RESET'
    assert c['db_session'].query(DeviceEvent).count() == 1  # Audit retained.
    assert c['db_session'].query(Order).count() == 0
    assert c['db_session'].query(Debt).count() == 0
    assert c['db_session'].query(WalletTransaction).count() == 0


@pytest.mark.parametrize('kind', ['orders', 'debts', 'wallet_transactions', 'inventory_movements'])
def test_any_financial_or_inventory_record_blocks_reset_and_delete(reset_case, kind):
    c = reset_case; db = c['db_session']; sid = c['session'].id
    if kind == 'orders':
        db.add(Order(session_id=sid, user_id=c['customer'].id, order_code='RESET-ORDER', currency='VND'))
    elif kind == 'debts':
        order = Order(user_id=c['customer'].id, order_code='OTHER-ORDER', currency='VND'); db.add(order); db.flush()
        db.add(Debt(session_id=sid, user_id=c['customer'].id, order_id=order.id, original_amount=1000, remaining_amount=1000))
    elif kind == 'wallet_transactions':
        db.add(WalletTransaction(session_id=sid, wallet_id=c['wallet'].id, transaction_code='RESET-TX',
            transaction_type=WalletTransactionType.PURCHASE, amount=1000, balance_before=50000, balance_after=49000))
    else:
        seed_demo_inventory(db, c['cabinet']); product = db.scalar(select(Product).limit(1))
        db.add(InventoryMovement(session_id=sid, cabinet_id=c['cabinet'].id, product_id=product.id,
            movement_type='sale', quantity_delta=-1, quantity_before=2, quantity_after=1))
    db.commit()
    response = c['start']()
    assert response.status_code == 409, response.text
    assert kind in response.json()['error']['details']['records']
    assert db.get(ShoppingSession, sid) is not None and db.query(SessionReset).count() == 0


def test_other_active_session_is_not_cleared(reset_case, user_factory):
    c = reset_case; other = ShoppingSession(session_code='OTHER', user_id=user_factory().id,
        cabinet_id=c['cabinet'].id, status=ShoppingSessionStatus.SHOPPING)
    c['db_session'].add(other); c['db_session'].commit()
    assert c['start']().status_code == 409
    assert c['db_session'].get(ShoppingSession, other.id).status == ShoppingSessionStatus.SHOPPING


def test_hard_delete_disabled_in_production_even_when_flag_is_set(reset_case, monkeypatch):
    c = reset_case; operation = c['start']().json(); assert c['ack'](operation).status_code == 200
    monkeypatch.setattr(settings, 'ADMIN_SESSION_HARD_DELETE_ENABLED', True)
    monkeypatch.setattr(settings, 'RUNTIME_ENVIRONMENT', 'production')
    monkeypatch.setattr(settings, 'ACADEMIC_DEMO_MODE', True)
    result = c['client'].post(c['url'].replace('/reset', '/hard-delete'), headers=c['admin_headers'],
        json={**c['body'], 'confirm_hard_delete': True})
    assert result.status_code == 409
    assert c['db_session'].get(ShoppingSession, c['session'].id) is not None


def test_hard_delete_local_fixture_preserves_tombstone_and_evidence(reset_case, monkeypatch):
    c = reset_case; sid = c['session'].id
    operation = c['start']().json(); assert c['ack'](operation).status_code == 200
    # Test-only substitute for an already verified isolated demo runtime marker.
    monkeypatch.setattr(SessionResetService, 'hard_delete_enabled', lambda self: True)
    url = c['url'].replace('/reset', '/hard-delete')
    assert c['client'].post(url, headers=c['admin_headers'], json=c['body']).status_code == 422
    result = c['client'].post(url, headers=c['admin_headers'], json={**c['body'], 'confirm_hard_delete': True})
    assert result.status_code == 200, result.text
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, sid) is None
    reset = c['db_session'].scalar(select(SessionReset))
    assert reset.gateway_receipt['backend_archive']['session']['session_code'] == 'RESET-TEST'
    with pytest.raises(UnlockValidationError): ensure_session_not_reset(c['db_session'], sid)
    assert c['client'].get(f"/api/v1/admin/sessions/{sid}", headers=c['admin_headers']).json()['deleted'] is True


def test_sqlite_concurrent_reset_requests_are_one_durable_operation(reset_case, tmp_path):
    c = reset_case; source = c['db_session'].connection().connection.driver_connection
    import sqlite3
    path = tmp_path/'reset-concurrency.db'
    with sqlite3.connect(path) as target: source.backup(target)
    engine = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread': False, 'timeout': 10})
    sid, aid = c['session'].id, c['admin'].id
    def request():
        with Session(engine) as db:
            return SessionResetService(db).request(sid, aid, ResetSessionRequest(**c['body']))['operation_id']
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: request(), range(2)))
    assert results[0] == results[1]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(SessionReset)) == 1
        with pytest.raises(UnlockValidationError): ensure_session_not_reset(db, sid)
    engine.dispose()


def test_reset_migration_is_additive_and_downgrade_preserves_tombstones(tmp_path):
    spec = importlib.util.spec_from_file_location('reset_migration', Path(__file__).parents[1]/'migrations/versions/20261029_0022_session_resets.py')
    migration = importlib.util.module_from_spec(spec); spec.loader.exec_module(migration)
    engine = create_engine(f'sqlite:///{tmp_path / "migration.db"}')
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE shopping_sessions (id TEXT PRIMARY KEY, status TEXT)'))
        connection.execute(text("INSERT INTO shopping_sessions VALUES ('original','pending_checkout')"))
        with Operations.context(MigrationContext.configure(connection)): migration.upgrade()
        assert connection.execute(text('SELECT * FROM shopping_sessions')).all() == [('original','pending_checkout')]
        with Operations.context(MigrationContext.configure(connection)): migration.downgrade()
        with Operations.context(MigrationContext.configure(connection)): migration.upgrade()
        connection.execute(text("INSERT INTO session_resets (id,session_id,cabinet_id,admin_id,session_code,previous_status,reason,state) VALUES (:id,:session,:cabinet,:admin,'TEST','shopping','TEST ONLY','RESET_PENDING')"),
            {'id': uuid4().hex, 'session': uuid4().hex, 'cabinet': uuid4().hex, 'admin': uuid4().hex})
        with pytest.raises(RuntimeError):
            with Operations.context(MigrationContext.configure(connection)): migration.downgrade()
    engine.dispose()
