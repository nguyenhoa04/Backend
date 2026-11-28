"""Canonical 65,000 VND cart on disposable copies of the migrated local DB.

Only synthetic accounts/cabinets are written. Canonical products are reused,
never repriced. Pi UART/cameras are replaced by the existing test doubles.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from threading import Barrier, Thread
import time

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
import uvicorn

from test_migrated_partial_payment import case, finalize

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'edge/pi_gateway'))

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import create_access_token
from app.models.cabinet_inventory import CabinetInventory
from app.models.debt import Debt
from app.models.debt_repayment import DebtRepayment
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.session_finalization import SessionFinalRequest
from app.services.session_finalization_service import SessionFinalizationService
from app.services.shopping_session_service import ShoppingSessionService
from main import app
from terms_fixtures import accept_test_terms
from edge.pi_gateway.tests.test_checkout import pipeline, make_controller
from backend_client import BackendClient

CART = [('pepsi_can_330ml',1,15000), ('pocky_strawberry_38g',1,30000), ('nabati_cheese_50g',2,10000)]


@pytest.fixture
def canonical(case):
    c=case
    assert settings.MIN_WALLET_BALANCE_TO_UNLOCK==10000
    c['canonical_stocks']=[]
    for sku,quantity,price in CART:
        product=c['db'].scalar(select(Product).where(Product.sku==sku))
        assert product is not None and product.unit_price==price
        stock=CabinetInventory(cabinet_id=c['cabinet'].id,product_id=product.id,sku=sku,
            product_name=product.name,unit_price=product.unit_price,
            unit_weight_grams=product.unit_weight_grams,quantity=10)
        c['db'].add(stock); c['canonical_stocks'].append(stock)
    c['db'].commit()
    return c


def prepare(c):
    accept_test_terms(c['db'],c['user'].id)  # TEST ONLY on this per-test copy.
    c['wallet'].balance=Decimal(50000); c['db'].commit()
    ids=[]
    def event(kind,identity,payload):
        response=c['client'].post('/api/v1/device-events',headers={**c['headers'],'Idempotency-Key':identity},json={
            'cabinet_id':str(c['cabinet'].id),'session_id':str(c['session'].id),'device_type':'raspberry_pi',
            'device_code':c['cabinet'].device_code,'event_type':kind,'correlation_id':identity,'payload_json':payload})
        assert response.status_code==201,response.text
    for sequence,(sku,quantity,price) in enumerate(CART,1):
        identity=f'TEST-{c["session"].id}-canonical-{sequence}'; ids.append(identity)
        event('product_interaction',identity,dict(event_id=identity,interaction_sequence=sequence,
            status='CONFIRMED',action='PICKUP',sku_id=sku,quantity=quantity,
            source_shelf='shelf_1' if sku.startswith('pepsi') else 'shelf_2',placement_status='CORRECT'))
    event('checkout_started',f'TEST-{c["session"].id}-close',dict(lock_confirmed=True,door_closed_at_unix_ms=1780000000000))
    return dict(session_id=str(c['session'].id),final_event_id=f'{c["session"].id}:final',
        final_status='FAST_FINAL',reconcile_status='RESOLVED',cart_version=3,
        last_interaction_sequence=3,last_interaction_event_id=ids[-1],interaction_event_ids=ids,
        final_items=[dict(sku=sku,quantity=quantity) for sku,quantity,_ in CART],
        expected_weight_per_shelf={'shelf_1':570,'shelf_2':570},
        actual_final_weight_per_shelf={'shelf_1':570,'shelf_2':570},lock_confirmed=True,
        door_closed_at_unix_ms=1780000000000,suspicious_shelves=[],abnormal_events=[],reasons=[],trace={})


def assert_settled(c,ack):
    assert ack['ack_state']=='COMPLETED' and ack['settlement_state']=='SETTLED_WITH_DEBT'
    assert (ack['total'],ack['charged'],ack['debt_original'],ack['debt_remaining'],ack['wallet_balance_after'])==(65000,50000,15000,15000,0)
    assert ack['payment_status']=='partially_paid'
    db=c['db']; db.expire_all()
    order=db.scalar(select(Order).where(Order.session_id==c['session'].id))
    assert order.final_amount==65000 and order.payment_status.value=='partially_paid'
    assert db.get(ShoppingSession,c['session'].id).status==ShoppingSessionStatus.COMPLETED
    assert db.get(Wallet,c['wallet'].id).balance==0
    debts=list(db.scalars(select(Debt).where(Debt.order_id==order.id)))
    assert len(debts)==1 and debts[0].original_amount==debts[0].remaining_amount==15000
    captures=list(db.scalars(select(WalletTransaction).where(WalletTransaction.session_id==c['session'].id,
        WalletTransaction.transaction_type==WalletTransactionType.PURCHASE)))
    assert len(captures)==1 and captures[0].amount==50000
    assert db.scalar(select(func.count()).select_from(InventoryMovement).where(InventoryMovement.order_id==order.id))==3
    lines={i.sku_snapshot:(i.unit_price,i.quantity) for i in db.scalars(select(OrderItem).where(OrderItem.order_id==order.id))}
    assert lines=={sku:(price,quantity) for sku,quantity,price in CART}
    assert [db.get(CabinetInventory,s.id).quantity for s in c['canonical_stocks']]==[9,9,8]


def test_canonical_cart_65000_settles_once(canonical):
    c=canonical; body=prepare(c); ack=finalize(c,body)
    assert_settled(c,ack)
    for _ in range(3): assert finalize(c,body)==ack
    assert_settled(c,ack)
    folder=Path(os.environ['DEBT_REHEARSAL_DIRECTORY'])
    (folder/'canonical-settlement-receipt.json').write_text(json.dumps(ack,indent=2)+'\n')


def test_canonical_debt_repayment_then_9999_and_10000_unlock(canonical):
    c=canonical; assert_settled(c,finalize(c,prepare(c)))
    def unlock(): return c['client'].post('/api/v1/sessions/request-unlock',headers=c['auth'],json={'cabinet_code':c['cabinet'].cabinet_code})
    def topup(amount,key): return c['client'].post(f'/api/v1/wallets/users/{c["user"].id}/topup',
        headers={**c['auth'],'Idempotency-Key':key},json={'amount':str(amount)})
    assert unlock().status_code==409
    first=topup(5000,'TEST-pay-part')
    assert first.status_code==200 and topup(5000,'TEST-pay-part').json()==first.json()
    assert unlock().status_code==409
    assert topup(10000,'TEST-clear-debt').status_code==200
    assert unlock().status_code==409  # Debt zero, wallet zero.
    assert topup(9999,'TEST-below-minimum').status_code==200
    assert unlock().status_code==409
    assert topup(1,'TEST-reach-minimum').status_code==200
    assert unlock().status_code==201  # No Pi is polling this synthetic cabinet.
    c['db'].expire_all()
    assert c['db'].get(Wallet,c['wallet'].id).balance==10000
    assert c['db'].scalar(select(Debt).where(Debt.user_id==c['user'].id)).remaining_amount==0
    assert c['db'].scalar(select(Order).where(Order.session_id==c['session'].id)).payment_status.value=='paid'


@pytest.mark.parametrize('recovery',[False,True])
def test_canonical_concurrent_final_or_restart_is_idempotent(canonical,monkeypatch,recovery):
    c=canonical; body=prepare(c)
    if recovery:
        monkeypatch.setattr(settings,'AUTO_PAY_ON_FINALIZE',False)
        assert finalize(c,body)['ack_state']=='PAYMENT_REQUIRED'
        monkeypatch.setattr(settings,'AUTO_PAY_ON_FINALIZE',True)
    barrier=Barrier(4)
    def worker(_):
        with Session(c['engine'],expire_on_commit=False) as db:
            barrier.wait(timeout=10)
            if recovery:
                order=db.scalar(select(Order).where(Order.session_id==c['session'].id))
                _,session=ShoppingSessionService(db).resume_committed_finalize(order)
                return session.status.value
            return SessionFinalizationService(db).process(c['session'].id,SessionFinalRequest.model_validate(body))['ack_state']
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(worker,range(4)))==(['completed']*4 if recovery else ['COMPLETED']*4)
    assert_settled(c,finalize(c,body))


def test_canonical_review_never_moves_money(canonical):
    c=canonical; body=prepare(c)
    body.update(final_status='REVIEW_REQUIRED',reconcile_status='REVIEW_REQUIRED',reasons=['TEST uncertain close'])
    assert finalize(c,body)['ack_state']=='REVIEW_REQUIRED'
    c['db'].expire_all()
    assert c['db'].get(Wallet,c['wallet'].id).balance==50000
    for model in (Order,Debt,WalletTransaction):
        assert c['db'].scalar(select(func.count()).select_from(model).where(model.session_id==c['session'].id))==0


def deliver_pi(c,p,body,*,lose_response=False):
    p.session_id=str(c['session'].id); p.processor.start_session(p.session_id)
    calls=[]
    def transport(request):
        if request.method=='POST':
            payload=json.loads(request.content); calls.append(payload)
            response=c['client'].post(request.url.path,headers=c['headers'],json=payload)
            assert response.status_code==200,response.text
            if lose_response and len(calls)==1:
                raise httpx.ReadTimeout('TEST lost response after commit',request=request)
        else:
            response=c['client'].get(request.url.path,headers=c['headers'])
        return httpx.Response(response.status_code,json=response.json())
    def client(): return BackendClient(replace(p.settings,device_code=c['cabinet'].device_code),queue=p.queue,
        client=httpx.Client(transport=httpx.MockTransport(transport),base_url='http://backend/api/v1'))
    p.backend=client()
    item=p.queue.enqueue(item_type='session:session_final',endpoint=f'/sessions/{p.session_id}/session-final',
        payload=body,session_id=p.session_id,event_id=body['final_event_id'],idempotency_key=body['final_event_id'])
    if lose_response:
        assert not p.backend._send_queue_item(item)
        p.queue.mark_failed(item.id,error='TEST retry after restart',retry_delay_seconds=0)
        p.backend=client()
    assert p.backend._send_queue_item(p.queue.get_by_id(item.id))
    ack=p.backend.session_final_ack(p.session_id)
    assert_settled(c,ack)
    controller,commands=make_controller(p)
    controller._checkout.final_payload=body; controller._checkout.boundary=10
    controller._hardware.door_state='unknown'; controller._hardware.lock_state='unknown'
    controller._maybe_finalize_session(force=True)
    assert controller.session is not None
    controller._hardware.door_state='closed'; controller._hardware.lock_state='locked'
    controller._checkout.confirm_lock(door_closed=True)
    controller._maybe_finalize_session(force=True)
    assert controller.session is None and 'UNLOCK' not in commands
    assert client().session_final_ack(p.session_id)==ack  # Durable after restart.
    assert all(payload==body for payload in calls)
    return ack


@pytest.mark.parametrize('lose_response',[False,True])
def test_pi_consumes_canonical_backend_debt_receipt(canonical,pipeline,lose_response):
    c=canonical; ack=deliver_pi(c,pipeline,prepare(c),lose_response=lose_response)
    assert ack['settlement_state']=='SETTLED_WITH_DEBT'


@pytest.mark.skipif(os.environ.get('DEBT_RUN_FLUTTER_E2E')!='true',reason='Explicit loopback Flutter integration only')
def test_flutter_repositories_and_pi_use_canonical_migrated_settlement(canonical,pipeline):
    c=canonical; deliver_pi(c,pipeline,prepare(c))
    server_socket=socket.socket(); server_socket.bind(('127.0.0.1',0)); server_socket.listen(128)
    port=server_socket.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='warning',lifespan='off'))
    thread=Thread(target=server.run,kwargs={'sockets':[server_socket]},daemon=True)
    folder=Path(os.environ['DEBT_REHEARSAL_DIRECTORY'])
    original_dependency=app.dependency_overrides[get_db]
    redesign_engine=None
    try:
        thread.start(); deadline=time.monotonic()+15
        while not server.started and thread.is_alive() and time.monotonic()<deadline: time.sleep(.02)
        assert server.started
        flutter=shutil.which('flutter'); assert flutter
        env={**os.environ,'DEBT_E2E_URL':f'http://127.0.0.1:{port}',
            'DEBT_E2E_TOKEN':create_access_token(str(c['user'].id)),
            'DEBT_E2E_SESSION':str(c['session'].id),'DEBT_E2E_USER':str(c['user'].id),
            'DEBT_E2E_CABINET':c['cabinet'].cabinet_code,'DEBT_E2E_DEBT':'15000',
            'DEBT_E2E_MINIMUM':'10000','DEBT_E2E_TOPUP':'25000'}
        results={}
        for label,mobile in [('main',ROOT/'mobile'),('redesign',Path('/private/tmp/Backend-mobile-ui-redesign/mobile'))]:
            if not mobile.is_dir(): continue
            # Each client gets an untouched copy of the just-settled TEST case.
            if label=='main':
                clone=folder/'settled-loopback-template.db'
                with c['engine'].connect() as conn:
                    import sqlite3
                    with sqlite3.connect(clone) as target: conn.connection.driver_connection.backup(target)
            else:
                # Main Flutter repayment must not influence the redesign test.
                from sqlalchemy import create_engine,event
                copied=folder/'redesign-loopback-case.db'; shutil.copyfile(clone,copied)
                redesign_engine=create_engine(f'sqlite:///{copied}',connect_args={'check_same_thread':False})
                @event.listens_for(redesign_engine,'connect')
                def foreign_keys(connection,_): connection.execute('PRAGMA foreign_keys=ON')
                def dependency():
                    with Session(redesign_engine) as db: yield db
                app.dependency_overrides[get_db]=dependency
            log=folder/f'canonical-flutter-{label}.log'
            with log.open('w') as output:
                result=subprocess.run([flutter,'test','test/debt_live_backend_test.dart','--reporter','expanded'],
                    cwd=mobile,env=env,stdout=output,stderr=subprocess.STDOUT,timeout=180)
            results[label]=result.returncode
            assert result.returncode==0,log.read_text()[-15000:]
        (folder/'canonical-flutter-results.json').write_text(json.dumps(results,indent=2)+'\n')
        c['db'].expire_all()
        assert c['db'].get(Wallet,c['wallet'].id).balance==10000
        assert c['db'].scalar(select(Debt).where(Debt.user_id==c['user'].id)).remaining_amount==0
        assert c['db'].scalar(select(func.count()).select_from(DebtRepayment).join(Debt,
            Debt.id==DebtRepayment.debt_id).where(Debt.user_id==c['user'].id))==1
    finally:
        server.should_exit=True; thread.join(timeout=15); server_socket.close()
        app.dependency_overrides[get_db]=original_dependency
        if redesign_engine is not None: redesign_engine.dispose()
        assert not thread.is_alive(),'Disposable loopback server failed to stop'
