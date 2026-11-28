"""Integration on per-test copies of a rehearsed real schema, never create_all.

No hardware or network server is used. Synthetic actors and TEST-ONLY legal
fixtures exist solely in further disposable copies, not the preserved migration
copy, backup or source. Run via the explicit environment in the activation report.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'backend/tests')]

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import create_access_token, hash_secret
import app.db.base  # Register relationships, without creating any schema.
from app.models.cabinet import Cabinet
from app.models.cabinet_inventory import CabinetInventory
from app.models.debt import Debt
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.product import Product
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.session_finalization import SessionFinalRequest
from app.services.session_finalization_service import SessionFinalizationService
from app.services.shopping_session_service import ShoppingSessionService
from app.services.terms_document_service import TermsDocumentService
from app.services.terms_acceptance_service import TermsAcceptanceService
from main import app
from terms_fixtures import TEST_CONTENT, accept_test_terms, publish_test_terms


def row_digest(rows):
    digest = hashlib.sha256()
    for row in sorted(repr(tuple(row)).encode() for row in rows):
        digest.update(len(row).to_bytes(8, 'big'))
        digest.update(row)
    return digest.hexdigest()


@pytest.fixture
def case(tmp_path):
    raw = os.environ.get('DEBT_REHEARSAL_DIRECTORY')
    if not raw:
        pytest.skip('Requires explicit private rehearsal directory; never uses a default DB')
    directory = Path(raw).resolve(strict=True)
    assert directory.parent == Path('/private/tmp') and directory.name.startswith('debt-runtime-rehearsal-')
    report = json.loads((directory/'results.json').read_text())
    assert report['success'] and report['source_and_env_unchanged']
    assert report['legal_state']['documents'] == report['legal_state']['consent_evidence'] == 0
    assert settings.DEBT_SETTLEMENT_ENABLED and settings.AUTO_PAY_ON_FINALIZE
    assert settings.MIN_WALLET_BALANCE_TO_UNLOCK == int(report['proposal']['MIN_WALLET_BALANCE_TO_UNLOCK'])
    assert not settings.AUTO_CREATE_TABLES and not settings.DEBT_PROCESSING_JOB_ENABLED
    assert settings.DATABASE_URL == f'sqlite:///{directory / "unused-app-guard.db"}'
    origin = directory/'migrated-copy.db'
    initial_hash = hashlib.sha256(origin.read_bytes()).hexdigest()
    database = tmp_path/'integration-copy.db'
    shutil.copyfile(origin, database)
    with sqlite3.connect(database) as check:
        legacy = {}
        for table in report['before']['tables']:
            if table == 'alembic_version':
                continue
            maximum = check.execute(f'SELECT coalesce(max(rowid),0) FROM "{table}"').fetchone()[0]
            legacy[table] = (maximum, row_digest(check.execute(f'SELECT * FROM "{table}"')))
    engine = create_engine(f'sqlite:///{database}', connect_args={'check_same_thread':False, 'timeout':20})

    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')

    def dependency():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app.dependency_overrides[get_db] = dependency
    suffix = uuid4().hex[:12]
    key = 'TEST-ONLY-DEVICE-'+suffix
    with Session(engine, expire_on_commit=False) as db:
        user = User(email=f'rehearsal-{suffix}@example.invalid', full_name='TEST ONLY', password_hash=hash_secret('TEST ONLY'))
        cabinet = Cabinet(cabinet_code='TEST-'+suffix, name='TEST ONLY — no hardware',
            device_code='TEST-PI-'+suffix, device_api_key_hash=hash_secret(key))
        product = Product(sku='test_sku_'+suffix, name='TEST ONLY', unit_price=13000, unit_weight_grams=200)
        db.add_all([user,cabinet,product]); db.flush()
        wallet = Wallet(user_id=user.id, currency='VND', balance=100000)
        session = ShoppingSession(session_code='TEST-SESSION-'+suffix, cabinet_id=cabinet.id,
            user_id=user.id, status=ShoppingSessionStatus.SHOPPING)
        stock = CabinetInventory(cabinet_id=cabinet.id, product_id=product.id, sku=product.sku,
            product_name=product.name, unit_price=13000, unit_weight_grams=200, quantity=10)
        db.add_all([wallet,session,stock]); db.commit()
        headers = {'X-Device-Code':cabinet.device_code,'X-Device-Key':key}
        auth = {'Authorization':'Bearer '+create_access_token(str(user.id))}
        with TestClient(app) as client:
            yield dict(db=db,client=client,user=user,cabinet=cabinet,product=product,
                wallet=wallet,session=session,stock=stock,headers=headers,auth=auth,engine=engine)
    app.dependency_overrides.clear()
    engine.dispose()
    with sqlite3.connect(database) as check:
        assert check.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert check.execute('PRAGMA foreign_key_check').fetchall() == []
        for table,(maximum,digest) in legacy.items():
            assert row_digest(check.execute(f'SELECT * FROM "{table}" WHERE rowid<=?',(maximum,))) == digest, table
    assert hashlib.sha256(origin.read_bytes()).hexdigest() == initial_hash


def prepare(c, balance=50000, consent=True):
    if consent:
        accept_test_terms(c['db'],c['user'].id)
    c['wallet'].balance=Decimal(balance); c['db'].commit()
    def event(kind,body,identity):
        response=c['client'].post('/api/v1/device-events',headers={**c['headers'],'Idempotency-Key':identity},json={
            'cabinet_id':str(c['cabinet'].id),'session_id':str(c['session'].id),
            'device_type':'raspberry_pi','device_code':c['cabinet'].device_code,
            'event_type':kind,'correlation_id':identity,'payload_json':body})
        assert response.status_code==201,response.text
    for sequence,quantity in ((1,4),(2,1)):
        identity=f'TEST-{c["session"].id}-{sequence}'
        event('product_interaction',dict(event_id=identity,interaction_sequence=sequence,
            status='CONFIRMED',action='PICKUP',sku_id=c['product'].sku,quantity=quantity,
            source_shelf='shelf_1',placement_status='CORRECT'),identity)
    event('checkout_started',dict(lock_confirmed=True,door_closed_at_unix_ms=1780000000000),f'TEST-close-{c["session"].id}')
    ids=[f'TEST-{c["session"].id}-{i}' for i in (1,2)]
    return dict(session_id=str(c['session'].id),final_event_id=f'{c["session"].id}:final',
        final_status='FAST_FINAL',reconcile_status='RESOLVED',cart_version=2,
        last_interaction_sequence=2,last_interaction_event_id=ids[-1],interaction_event_ids=ids,
        final_items=[dict(sku=c['product'].sku,quantity=5)],expected_weight_per_shelf={'shelf_1':1000},
        actual_final_weight_per_shelf={'shelf_1':1000},lock_confirmed=True,
        door_closed_at_unix_ms=1780000000000,suspicious_shelves=[],abnormal_events=[],reasons=[],trace={})


def finalize(c, body):
    response=c['client'].post(f'/api/v1/sessions/{c["session"].id}/session-final',headers=c['headers'],json=body)
    assert response.status_code in (200,202),response.text
    return response.json()


def assert_money(c,charged,debt,balance):
    db=c['db']; db.expire_all()
    orders=list(db.scalars(select(Order).where(Order.session_id==c['session'].id)))
    assert len(orders)==1
    assert orders[0].payment_status.value==('partially_paid' if charged and debt else 'unpaid' if debt else 'paid')
    assert db.get(Wallet,c['wallet'].id).balance==balance
    assert db.get(ShoppingSession,c['session'].id).status==ShoppingSessionStatus.COMPLETED
    debts=list(db.scalars(select(Debt).where(Debt.session_id==c['session'].id)))
    assert len(debts)==bool(debt)
    if debt: assert debts[0].original_amount==debts[0].remaining_amount==debt
    captures=list(db.scalars(select(WalletTransaction).where(WalletTransaction.session_id==c['session'].id,
        WalletTransaction.transaction_type==WalletTransactionType.PURCHASE)))
    assert len(captures)==bool(charged) and sum(t.amount for t in captures)==charged
    assert db.scalar(select(func.count()).select_from(InventoryMovement).where(
        InventoryMovement.order_id==orders[0].id))==1
    assert db.get(CabinetInventory,c['stock'].id).quantity==5


@pytest.mark.parametrize('balance,charged,debt,after',[(100000,65000,0,35000),(50000,50000,15000,0),(0,0,65000,0)])
def test_migrated_checkout_and_immutable_replays(case,balance,charged,debt,after):
    c=case; body=prepare(c,balance)
    ack=finalize(c,body)
    assert ack['ack_state']=='COMPLETED'
    assert ack['settlement_state']==('SETTLED_WITH_DEBT' if debt else 'FULLY_PAID')
    assert (ack['charged'],ack['debt_remaining'],ack['wallet_balance_after'])==(charged,debt,after)
    for _ in range(3): assert finalize(c,body)==ack
    assert_money(c,charged,debt,after)


@pytest.mark.parametrize('concurrent',[False,True])
def test_migrated_checkout_concurrency_and_restart(case,monkeypatch,concurrent):
    c=case; body=prepare(c)
    if not concurrent:
        monkeypatch.setattr(settings,'AUTO_PAY_ON_FINALIZE',False)
        assert finalize(c,body)['ack_state']=='PAYMENT_REQUIRED'
        monkeypatch.setattr(settings,'AUTO_PAY_ON_FINALIZE',True)
    barrier=Barrier(4)
    def worker(_):
        with Session(c['engine'],expire_on_commit=False) as db:
            barrier.wait(timeout=10)
            if concurrent:
                return SessionFinalizationService(db).process(c['session'].id,SessionFinalRequest.model_validate(body))['ack_state']
            order=db.scalar(select(Order).where(Order.session_id==c['session'].id))
            _,session=ShoppingSessionService(db).resume_committed_finalize(order)
            return session.status.value
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(worker,range(4)))==(['COMPLETED']*4 if concurrent else ['completed']*4)
    assert_money(c,50000,15000,0)


def test_migrated_review_has_no_financial_effect(case):
    c=case; body=prepare(c)
    body.update(final_status='REVIEW_REQUIRED',reconcile_status='REVIEW_REQUIRED',reasons=['TEST AI_TIMEOUT'])
    assert finalize(c,body)['ack_state']=='REVIEW_REQUIRED'
    db=c['db']; db.expire_all()
    assert db.get(Wallet,c['wallet'].id).balance==50000
    for model in (Order,Debt,WalletTransaction):
        assert db.scalar(select(func.count()).select_from(model).where(model.session_id==c['session'].id))==0
    assert db.get(CabinetInventory,c['stock'].id).quantity==10


@pytest.mark.parametrize('legal_state',['missing','draft','approved_without_consent'])
def test_migrated_legal_gate_never_invents_acceptance(case,legal_state):
    from datetime import datetime,timezone
    c=case
    if legal_state=='draft':
        TermsDocumentService(c['db']).create_draft(version='TEST-DRAFT',document_url='https://terms.invalid/draft.txt',
            body=TEST_CONTENT,approver_identity='TEST ONLY',approval_reference='TEST ONLY',
            approval_timestamp=datetime.now(timezone.utc))
        c['db'].commit()
    elif legal_state=='approved_without_consent': publish_test_terms(c['db'])
    body=prepare(c,consent=False)
    ack=finalize(c,body)
    assert ack['ack_state']=='RETRYABLE_FAILURE'
    assert ack['reason']=='terms_acceptance_required'
    assert not TermsAcceptanceService(c['db']).is_current_accepted(c['user'].id)
    c['db'].expire_all()
    assert c['db'].get(Wallet,c['wallet'].id).balance==50000
    assert c['db'].scalar(select(func.count()).select_from(Debt).where(Debt.user_id==c['user'].id))==0
    assert c['db'].scalar(select(func.count()).select_from(WalletTransaction).where(WalletTransaction.user_id==c['user'].id))==0


def test_migrated_topup_repayment_idempotency_and_unlock_policy(case):
    c=case; assert finalize(c,prepare(c))['ack_state']=='COMPLETED'
    def unlock():
        return c['client'].post('/api/v1/sessions/request-unlock',headers=c['auth'],json={'cabinet_code':c['cabinet'].cabinet_code})
    def topup(amount,key):
        return c['client'].post(f'/api/v1/wallets/users/{c["user"].id}/topup',
            headers={**c['auth'],'Idempotency-Key':key},json={'amount':str(amount)})
    assert unlock().status_code==409
    first=topup(5000,'TEST-partial-repayment')
    assert first.status_code==200,first.text
    assert topup(5000,'TEST-partial-repayment').json()==first.json()
    assert unlock().status_code==409
    assert topup(10000,'TEST-pay-rest').status_code==200
    assert unlock().status_code==409
    assert topup(50000,'TEST-fund-next').status_code==200
    assert unlock().status_code==201  # In-process API only; no Pi/physical unlock.
    c['db'].expire_all()
    assert c['db'].get(Wallet,c['wallet'].id).balance==50000
    assert c['db'].scalar(select(Debt).where(Debt.user_id==c['user'].id)).remaining_amount==0
    assert c['db'].scalar(select(Order).where(Order.session_id==c['session'].id)).payment_status.value=='paid'


def test_migrated_concurrent_duplicate_topup_repay_once(case):
    from app.services.wallet_service import WalletService
    c=case; assert finalize(c,prepare(c))['ack_state']=='COMPLETED'
    barrier=Barrier(4)
    def worker(_):
        with Session(c['engine']) as db:
            barrier.wait(timeout=10)
            return WalletService(db).topup_wallet(user_id=c['user'].id,amount=Decimal(25000),
                idempotency_key='TEST-concurrent-topup')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker,range(4)))
    c['db'].expire_all()
    assert c['db'].get(Wallet,c['wallet'].id).balance==10000
    assert c['db'].scalar(select(Debt).where(Debt.user_id==c['user'].id)).remaining_amount==0
    assert c['db'].scalar(select(func.count()).select_from(WalletTransaction).where(
        WalletTransaction.user_id==c['user'].id,WalletTransaction.transaction_type==WalletTransactionType.TOPUP))==1


def test_migrated_debt_uniqueness_is_database_enforced(case):
    c=case; assert finalize(c,prepare(c))['ack_state']=='COMPLETED'
    with Session(c['engine']) as db:
        original=db.scalar(select(Debt).where(Debt.user_id==c['user'].id))
        db.add(Debt(user_id=original.user_id,order_id=original.order_id,session_id=original.session_id,
            original_amount=15000,remaining_amount=15000))
        with pytest.raises(IntegrityError,match='UNIQUE constraint failed: debts.order_id'):
            db.flush()
        db.rollback()
    assert_money(c,50000,15000,0)


def test_migrated_mismatched_display_hash_cannot_create_consent(case):
    c=case; document=publish_test_terms(c['db'])
    response=c['client'].post('/api/v1/terms/acceptance',headers=c['auth'],json={
        'terms_version':document.terms_version,'displayed_content_hash':'0'*64})
    assert response.status_code==409,response.text
    assert not TermsAcceptanceService(c['db']).is_current_accepted(c['user'].id)
