from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token
from app.models.device_event import DeviceEvent
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.payment_attempt import PaymentAttempt
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.payment_service import PaymentService
from test_loadcell_flow import seed_demo_inventory


@pytest.fixture
def checkout_case(client, cabinet_factory, user_factory, device_headers_for_cabinet, db_session):
    cabinet = cabinet_factory(cabinet_code="CAB-FINAL")
    user = user_factory(email="final@example.com")
    seed_demo_inventory(db_session, cabinet)
    session = ShoppingSession(session_code="FINAL-CASE", cabinet_id=cabinet.id, user_id=user.id,
                              status=ShoppingSessionStatus.SHOPPING)
    wallet = Wallet(user_id=user.id, currency="VND", balance=Decimal("100000"))
    db_session.add_all([session, wallet]); db_session.commit()
    headers = device_headers_for_cabinet(cabinet)
    def event(kind, body, identity):
        return client.post("/api/v1/device-events", headers={**headers, "Idempotency-Key": identity}, json={
            "cabinet_id": str(cabinet.id), "session_id": str(session.id), "device_type": "raspberry_pi",
            "device_code": cabinet.device_code, "event_type": kind, "correlation_id": identity, "payload_json": body})
    def product(sequence=1, identity="interaction-1", quantity=1):
        return event("product_interaction", {"event_id": identity, "interaction_sequence": sequence,
            "status": "CONFIRMED", "action": "PICKUP", "sku_id": "milo_180ml", "quantity": quantity,
            "source_shelf": "shelf_1", "placement_status": "CORRECT"}, identity)
    def close():
        response = event("checkout_started", {"lock_confirmed": True, "door_closed_at_unix_ms": 1780000000000}, "checkout")
        assert response.status_code == 201, response.text
    def body(ids=None, version=1, quantity=1):
        ids = ["interaction-1"] if ids is None else ids
        return {"session_id": str(session.id), "final_event_id": f"{session.id}:final",
            "final_status": "FAST_FINAL", "reconcile_status": "RESOLVED", "cart_version": version,
            "last_interaction_sequence": len(ids), "last_interaction_event_id": ids[-1] if ids else None,
            "interaction_event_ids": ids, "final_items": [{"sku": "milo_180ml", "quantity": quantity}] if quantity else [],
            "expected_weight_per_shelf": {"shelf_1": 570}, "actual_final_weight_per_shelf": {"shelf_1": 570},
            "lock_confirmed": True, "door_closed_at_unix_ms": 1780000000000, "suspicious_shelves": [],
            "abnormal_events": [], "reasons": [], "trace": {"door_closed_detected_at_unix_ms": 1780000000000}}
    def final(payload=None):
        return client.post(f"/api/v1/sessions/{session.id}/session-final", headers=headers, json=payload or body())
    return locals()


def test_complete_stream_pays_once_in_one_transaction(checkout_case, monkeypatch):
    c = checkout_case
    settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201
    c["close"]()
    commits = []
    original = Session.commit
    def count_commit(db):
        commits.append(1); return original(db)
    monkeypatch.setattr(Session, "commit", count_commit)
    response = c["final"]()
    assert response.status_code == 200, response.text
    assert response.json()["ack_state"] == "COMPLETED"
    assert response.json()["wallet_balance"] == "88000.00"
    assert len(commits) == 1
    for _ in range(3):
        retry = c["final"]()
        assert retry.json() == response.json()
    assert len(commits) == 1
    db = c["db_session"]; db.expire_all()
    assert len(list(db.scalars(select(Order)))) == 1
    assert len(list(db.scalars(select(WalletTransaction)))) == 1
    assert len(list(db.scalars(select(PaymentAttempt)))) == 1
    assert len(list(db.scalars(select(InventoryMovement)))) == 1
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.COMPLETED
    assert db.scalar(select(Order)).payment_status.value == "paid"


def test_missing_event_is_retryable_barrier_and_never_debits(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    c["close"]()
    for _ in range(2):
        response = c["final"]()
        assert response.status_code == 202 and response.json()["ack_state"] == "AWAITING_EVENTS"
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    assert not list(db.scalars(select(Order))) and not list(db.scalars(select(WalletTransaction)))
    assert c["product"]().status_code == 201
    response = c["final"]()
    assert response.json()["ack_state"] == "COMPLETED"


@pytest.mark.parametrize("conflict", ["version", "items", "stream", "extra"])
def test_authoritative_assertion_conflict_blocks_payment(checkout_case, conflict):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201
    c["close"](); body = c["body"]()
    if conflict == "version": body["cart_version"] = 99
    if conflict == "items": body["final_items"][0]["quantity"] = 2
    if conflict == "stream": body["interaction_event_ids"] = ["different"]; body["last_interaction_event_id"] = "different"
    if conflict == "extra": assert c["product"](2, "interaction-2").status_code == 201
    response = c["final"](body)
    assert response.status_code == 200 and response.json()["ack_state"] == "REVIEW_REQUIRED"
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    assert not list(db.scalars(select(Order)))
    assert c["final"](body).json() == response.json()


def test_review_required_and_unproven_close_never_charge(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201
    response = c["final"]()
    assert response.json()["ack_state"] == "REVIEW_REQUIRED"
    assert response.json()["reason"] == "missing_physical_close_or_lock_proof"


def test_payment_failure_rolls_back_order_inventory_and_debit(checkout_case, monkeypatch):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"]()
    original = PaymentService.complete_wallet_payment
    def fail_after_debit(self, *args, **kwargs):
        original(self, *args, **kwargs)
        from app.core.exceptions import BusinessValidationError
        raise BusinessValidationError("injected failure after wallet flush")
    monkeypatch.setattr(PaymentService, "complete_wallet_payment", fail_after_debit)
    response = c["final"]()
    assert response.json()["ack_state"] == "RETRYABLE_FAILURE"
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    for model in (Order, WalletTransaction, InventoryMovement, PaymentAttempt):
        assert not list(db.scalars(select(model)))
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert db.get(SessionFinalization, c["session"].id).status == "RETRYABLE_FAILURE"


def test_duplicate_sequence_and_changed_final_identity_are_rejected(checkout_case):
    c = checkout_case
    assert c["product"]().status_code == 201
    assert c["product"](1, "other-event").status_code == 409
    c["close"](); assert c["final"]().status_code == 200
    changed = c["body"](); changed["cart_version"] = 2
    assert c["final"](changed).status_code == 409
    changed["final_event_id"] = "different-final"
    assert c["final"](changed).status_code == 422


def test_session_order_payment_uniqueness_is_database_enforced(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"](); c["final"]()
    db = c["db_session"]; db.expire_all(); existing = db.scalar(select(Order))
    duplicate = Order(order_code="SECOND-ORDER", session_id=existing.session_id, user_id=existing.user_id,
                      subtotal_amount=12000, final_amount=12000, discount_amount=0, currency="VND")
    db.add(duplicate)
    with pytest.raises(IntegrityError): db.flush()
    db.rollback()
    purchase = db.scalar(select(WalletTransaction))
    duplicate_purchase = WalletTransaction(wallet_id=purchase.wallet_id, user_id=purchase.user_id,
        order_id=purchase.order_id, session_id=purchase.session_id, transaction_code="SECOND-PURCHASE",
        transaction_type=WalletTransactionType.PURCHASE, amount=12000, balance_before=88000, balance_after=76000)
    db.add(duplicate_purchase)
    with pytest.raises(IntegrityError): db.flush()
    db.rollback()


def test_checkout_realtime_processing_receipt_and_reconnect(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201
    def connect():
        return c["client"].websocket_connect(f"/api/v1/ws/sessions/{c['session'].id}/temp-cart")
    def authenticate(ws):
        ws.send_json({"type": "authenticate", "access_token": create_access_token(str(c["user"].id)), "include_lifecycle": True})
        assert ws.receive_json()["type"] == "temp_cart.connected"
        assert ws.receive_json()["type"] == "temp_cart.snapshot"
        return ws.receive_json()["data"]
    with connect() as ws:
        first = authenticate(ws)
        c["close"]()
        processing = ws.receive_json()["data"]
        assert processing["status"] == "processing" and processing["payment_status"] is None
        assert processing["lifecycle_version"] > first["lifecycle_version"]
        c["final"]()
        receipt = ws.receive_json()["data"]
        assert receipt["status"] == "completed" and receipt["payment_status"] == "paid"
        assert receipt["wallet_balance"] == "88000.00" and receipt["order"]["items"][0]["quantity"] == 1
        assert receipt["lifecycle_version"] > processing["lifecycle_version"]
    with connect() as ws:
        latest = authenticate(ws)
        assert latest["status"] == "completed" and latest["wallet_balance"] == "88000.00"


def test_legacy_finalize_cannot_bypass_new_protocol_barrier(checkout_case):
    c = checkout_case
    assert c["product"]().status_code == 201; c["close"]()
    response = c["client"].post(f"/api/v1/sessions/{c['session'].id}/finalize-cart",
        headers={**c["headers"], "Idempotency-Key": "legacy-bypass"},
        json={"items": [{"sku": "milo_180ml", "quantity": 1}]})
    assert response.status_code == 409 and "SESSION_FINAL" in response.text


def test_empty_final_completes_without_wallet_charge(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True; c["close"]()
    response = c["final"](c["body"](ids=[], version=0, quantity=0))
    assert response.json()["ack_state"] == "COMPLETED"
    assert response.json()["wallet_balance"] == "100000.00"
    assert not list(c["db_session"].scalars(select(WalletTransaction)))


def test_explicit_review_final_never_creates_order_or_purchase(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"]()
    body = c["body"](); body.update(final_status="REVIEW_REQUIRED", reconcile_status="REVIEW_REQUIRED", reasons=["AI_TIMEOUT"])
    response = c["final"](body)
    assert response.json()["ack_state"] == "REVIEW_REQUIRED"
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    assert not list(db.scalars(select(Order))) and not list(db.scalars(select(WalletTransaction)))


def test_insufficient_balance_retains_unpaid_order_and_attempt(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    c["wallet"].balance = Decimal("100"); c["db_session"].commit()
    assert c["product"]().status_code == 201; c["close"]()
    assert c["final"]().json()["ack_state"] == "PAYMENT_FAILED"
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100
    assert not list(db.scalars(select(WalletTransaction)))
    assert db.scalar(select(Order)).payment_status.value == "unpaid"
    assert db.scalar(select(PaymentAttempt)).failure_code == "insufficient_balance"
    assert len(list(db.scalars(select(InventoryMovement)))) == 1
    assert db.get(ShoppingSession, c["session"].id).status == ShoppingSessionStatus.PENDING_CHECKOUT


def test_actual_missing_sequence_gap_waits_and_then_pays(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"](2, "interaction-2").status_code == 201; c["close"]()
    body = c["body"](["interaction-1", "interaction-2"], version=2, quantity=2)
    assert c["final"](body).json()["ack_state"] == "AWAITING_EVENTS"
    assert c["product"](1, "interaction-1").status_code == 201
    assert c["final"](body).json()["wallet_balance"] == "76000.00"


def test_concurrent_file_database_final_retries_debit_once(checkout_case, tmp_path):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import create_engine
    from app.schemas.session_finalization import SessionFinalRequest
    from app.services.session_finalization_service import SessionFinalizationService
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"]()
    db = c["db_session"]; db.commit()
    path = tmp_path / "concurrent-final.db"
    with sqlite3.connect(path) as destination:
        db.connection().connection.driver_connection.backup(destination)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 10})
    payload = SessionFinalRequest.model_validate(c["body"]()); barrier = Barrier(4)
    def run(_):
        with Session(engine) as transaction:
            barrier.wait()
            return SessionFinalizationService(transaction).process(c["session"].id, payload, cabinet_id=c["cabinet"].id)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(run, range(4)))
        assert all(receipt == receipts[0] and receipt["ack_state"] == "COMPLETED" for receipt in receipts)
        with Session(engine) as transaction:
            assert len(list(transaction.scalars(select(Order)))) == 1
            assert len(list(transaction.scalars(select(WalletTransaction)))) == 1
            assert transaction.get(Wallet, c["wallet"].id).balance == 88000
    finally:
        engine.dispose()


def test_completed_final_seals_cart_but_duplicate_product_still_acks(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"]()
    assert c["final"]().json()["ack_state"] == "COMPLETED"
    assert c["product"]().status_code == 201
    assert c["product"](2, "late-after-final").status_code == 409
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 88000
    assert not db.scalar(select(DeviceEvent).where(DeviceEvent.event_id == "late-after-final"))


def test_payment_uses_authoritative_cart_price_snapshot(checkout_case):
    from app.models.product import Product
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert c["product"]().status_code == 201; c["close"]()
    db = c["db_session"]
    product = db.scalar(select(Product).where(Product.sku == "milo_180ml"))
    product.unit_price = Decimal("99999"); db.commit()
    response = c["final"]()
    assert response.json()["ack_state"] == "COMPLETED" and response.json()["wallet_balance"] == "88000.00"
    db.expire_all(); assert db.scalar(select(Order)).final_amount == 12000
