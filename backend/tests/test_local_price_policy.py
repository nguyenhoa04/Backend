"""Requested local prices and 10,000 VND policy, using isolated fixtures only."""
from decimal import Decimal

import pytest
from sqlalchemy import select, func

from app.core.config import settings
from app.core.security import create_access_token
from app.models.product import Product
from app.models.order_item import OrderItem
from app.models.order import Order
from app.models.debt import Debt
from app.models.inventory_movement import InventoryMovement
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.models.user import UserRole
from app.schemas.product import ProductUpdateRequest
from app.services.product_service import ProductService
from test_session_finalization import checkout_case
from test_wallet_balance_guard import unlock_case
from terms_fixtures import accept_test_terms

PRICES = {'pepsi_can_330ml':15000, 'milo_180ml':12000,
          'nabati_cheese_50g':10000, 'pocky_strawberry_38g':30000}


def assert_result(c,response,*,charged,debt,balance):
    assert response.status_code==200,response.text
    ack=response.json()
    assert ack['ack_state']=='COMPLETED'
    assert ack['settlement_state']==('SETTLED_WITH_DEBT' if debt else 'FULLY_PAID')
    assert (ack['total'],ack['charged'],ack['debt_original'],ack['debt_remaining'],ack['wallet_balance_after'])==(65000,charged,debt,debt,balance)
    assert ack['payment_status']==('partially_paid' if charged and debt else 'unpaid' if debt else 'paid')
    db=c['db_session']; db.expire_all(); db.refresh(c['wallet'])
    assert c['wallet'].balance==balance
    assert db.get(ShoppingSession,c['session'].id).status==ShoppingSessionStatus.COMPLETED
    assert db.scalar(select(func.count()).select_from(Order))==1
    assert db.scalar(select(func.count()).select_from(Debt))==bool(debt)
    assert db.scalar(select(func.count()).select_from(InventoryMovement))==3
    captures=list(db.scalars(select(WalletTransaction).where(WalletTransaction.transaction_type==WalletTransactionType.PURCHASE)))
    assert len(captures)==bool(charged) and sum(t.amount for t in captures)==charged


@pytest.fixture
def priced_case(checkout_case, monkeypatch):
    c=checkout_case
    monkeypatch.setattr(settings,'DEBT_SETTLEMENT_ENABLED',True)
    monkeypatch.setattr(settings,'AUTO_PAY_ON_FINALIZE',True)
    monkeypatch.setattr(settings,'MIN_WALLET_BALANCE_TO_UNLOCK',10000)
    accept_test_terms(c['db_session'],c['user'].id)
    before={p.sku:p.id for p in c['db_session'].scalars(select(Product))}
    for sku,price in PRICES.items():
        ProductService(c['db_session']).update_product(before[sku],ProductUpdateRequest(unit_price=Decimal(price)))
    assert {p.sku:p.id for p in c['db_session'].scalars(select(Product))}==before
    th=c['db_session'].get(Product,before['th_true_milk_110ml'])
    assert th.unit_price==12000
    return c


def cart(c, balance=50000):
    c['wallet'].balance=Decimal(balance); c['db_session'].commit()
    items=[('pepsi_can_330ml',1),('pocky_strawberry_38g',1),('nabati_cheese_50g',2)]
    ids=[]
    for sequence,(sku,quantity) in enumerate(items,1):
        identity=f'priced-{sequence}'; ids.append(identity)
        response=c['event']('product_interaction',dict(event_id=identity,interaction_sequence=sequence,
            status='CONFIRMED',action='PICKUP',sku_id=sku,quantity=quantity,
            source_shelf='shelf_1' if sku.startswith('pepsi') else 'shelf_2',placement_status='CORRECT'),identity)
        assert response.status_code==201,response.text
    c['close']()
    body=c['body'](ids,version=3)
    body['final_items']=[dict(sku=sku,quantity=quantity) for sku,quantity in items]
    return body


def test_prices_reach_product_and_cabinet_apis(priced_case,user_factory):
    c=priced_case
    admin=user_factory(role=UserRole.ADMIN)
    headers={'Authorization':'Bearer '+create_access_token(str(admin.id))}
    response=c['client'].get('/api/v1/admin/products',headers=headers)
    assert response.status_code==200,response.text
    assert {p['sku']:Decimal(p['unit_price']) for p in response.json()['items'] if p['sku'] in PRICES}==PRICES
    response=c['client'].get(f'/api/v1/cabinets/code/{c["cabinet"].cabinet_code}/inventory',headers=headers)
    assert response.status_code==200,response.text
    assert {p['sku']:Decimal(p['unit_price']) for p in response.json()['items'] if p['sku'] in PRICES}==PRICES


@pytest.mark.parametrize('balance,charged,debt,after',[(100000,65000,0,35000),(50000,50000,15000,0),
                                                      (10000,10000,55000,0),(0,0,65000,0)])
def test_canonical_prices_checkout_and_debt(priced_case,balance,charged,debt,after):
    c=priced_case; body=cart(c,balance)
    first=c['final'](body)
    assert_result(c,first,charged=charged,debt=debt,balance=after)
    assert c['final'](body).json()==first.json()
    lines={i.sku_snapshot:(i.unit_price,i.quantity,i.line_total) for i in c['db_session'].scalars(select(OrderItem))}
    assert lines=={'pepsi_can_330ml':(15000,1,15000),'pocky_strawberry_38g':(30000,1,30000),
                   'nabati_cheese_50g':(10000,2,20000)}


@pytest.mark.parametrize('flow',['static','dynamic'])
@pytest.mark.parametrize('balance',[9999,10000])
@pytest.mark.parametrize('enabled',[False,True])
def test_10000_unlock_boundaries(unlock_case,monkeypatch,flow,balance,enabled):
    c=unlock_case
    monkeypatch.setattr(settings,'MIN_WALLET_BALANCE_TO_UNLOCK',10000)
    monkeypatch.setattr(settings,'DEBT_SETTLEMENT_ENABLED',enabled)
    if enabled: accept_test_terms(c['db_session'],c['user'].id)
    c['fund'](balance)
    response=c['unlock'](flow)
    assert response.status_code==(409 if balance==9999 else 201),response.text
    if balance==9999:
        details=response.json()['error']['details']
        assert details['minimum_balance']==10000
        assert Decimal(details['required'])==10000


def test_repayment_first_and_new_minimum(priced_case):
    c=priced_case; assert_result(c,c['final'](cart(c)),charged=50000,debt=15000,balance=0)
    headers={'Authorization':'Bearer '+create_access_token(str(c['user'].id))}
    def unlock():
        return c['client'].post('/api/v1/sessions/request-unlock',headers=headers,
            json={'cabinet_code':c['cabinet'].cabinet_code})
    def topup(amount,key):
        return c['client'].post(f'/api/v1/wallets/users/{c["user"].id}/topup',
            headers={**headers,'Idempotency-Key':key},json={'amount':str(amount)})
    assert unlock().status_code==409
    first=topup(10000,'repay-first')
    assert first.status_code==200,first.text
    assert topup(10000,'repay-first').json()==first.json()
    assert unlock().status_code==409  # Still owes 5,000.
    assert topup(14999,'clear-and-fund').status_code==200
    c['db_session'].refresh(c['wallet']); assert c['wallet'].balance==9999
    assert unlock().status_code==409
    assert topup(1,'reach-minimum').status_code==200
    assert unlock().status_code==201


def test_later_price_changes_preserve_completed_order_and_receipt(priced_case):
    c=priced_case; body=cart(c)
    first=c['final'](body)
    assert_result(c,first,charged=50000,debt=15000,balance=0)
    product=c['db_session'].scalar(select(Product).where(Product.sku=='pepsi_can_330ml'))
    ProductService(c['db_session']).update_product(product.id,ProductUpdateRequest(unit_price=Decimal(16000)))
    assert c['final'](body).json()==first.json()
    line=c['db_session'].scalar(select(OrderItem).where(OrderItem.sku_snapshot=='pepsi_can_330ml'))
    assert line.unit_price==15000 and line.line_total==15000
