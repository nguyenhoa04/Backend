from uuid import UUID

import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.models.order import Order
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.schemas.payment import PaymentRequest
from app.services.idempotency_service import IdempotencyService
from app.services.session_lifecycle_service import SessionLifecycleService
from test_loadcell_flow import (auth_headers, create_wallet, open_shopping_session,
                               seed_demo_inventory, send_device_event, topup_wallet)
from test_product_interaction_events import _event_payload


def prepare(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session, *, balance=100000):
    cabinet = cabinet_factory()
    seed_demo_inventory(db_session, cabinet)
    user = user_factory()
    create_wallet(client, str(user.id))
    topup_wallet(client, str(user.id), str(max(balance, 50000)), f"fund-{user.id}")
    headers = device_headers_for_cabinet(cabinet)
    session = open_shopping_session(client, cabinet, str(user.id), headers)
    if balance < 50000:
        from decimal import Decimal
        from app.services.wallet_service import WalletService
        service = WalletService(db_session)
        wallet = service.get_wallet_by_user_id(user.id)
        service.debit_wallet(wallet=wallet, amount=Decimal(50000 - balance),
            transaction_type=WalletTransactionType.DEBIT, transaction_code_prefix="OTHER",
            description="Concurrent wallet spending after unlock")
        db_session.commit()
    return cabinet, user, headers, session


def authenticate(websocket, user):
    websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id)),
                         "include_lifecycle": True})
    assert websocket.receive_json()["type"] == "temp_cart.connected"
    return lifecycle(websocket)


def lifecycle(websocket):
    while True:
        event = websocket.receive_json()
        if event["type"] in {"session.status", "session.status.snapshot"}:
            return event["data"]


def finalize(client, headers, session_id, key="finalize-life"):
    return client.post(f"/api/v1/sessions/{session_id}/finalize-cart", headers={**headers, "Idempotency-Key": key},
                       json={"items": [{"sku": "milo_180ml", "quantity": 1}]})


def ready(client, cabinet, headers, session):
    for event in ("door_closed", "cart_ready"):
        send_device_event(client, str(cabinet.id), session["id"], event, headers)


@pytest.mark.parametrize("auto_pay,balance,outcome", [
    (True, 100000, "completed"), (True, 0, "payment_failed"), (False, 100000, "pending_checkout"),
])
def test_realtime_reconciliation_finalize_payment_and_reconnect(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session, monkeypatch,
    auto_pay, balance, outcome, caplog,
):
    caplog.set_level("INFO")
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", auto_pay)
    cabinet, user, headers, session = prepare(client, cabinet_factory, device_headers_for_cabinet,
                                             user_factory, db_session, balance=balance)
    path = f"/api/v1/ws/sessions/{session['id']}/temp-cart"
    with client.websocket_connect(path) as ws:
        assert authenticate(ws, user)["status"] == "shopping"
        pickup = _event_payload(cabinet, session["id"], "lifecycle-milo-pickup")
        pickup["payload_json"].update(sku_id="milo_180ml", weight_delta_g=-190, expected_weight_g=190)
        assert client.post("/api/v1/device-events", json=pickup,
                           headers={**headers, "Idempotency-Key": "life-pickup"}).status_code == 201
        cart_event = ws.receive_json()
        assert cart_event["type"] == "temp_cart.updated"
        assert cart_event["data"]["total_quantity"] == 1
        assert db_session.get(ShoppingSession, UUID(session["id"])).status == ShoppingSessionStatus.SHOPPING
        response = client.post("/api/v1/device-telemetry/hardware-status", headers=headers, json={
            "session_id": session["id"], "door_state": "closed", "sync_state": "finalizing",
            "sync_message": "Checking cart...",
        })
        assert response.status_code == 200, response.text
        checking = lifecycle(ws)
        assert (checking["status"], checking["session_status"], checking["order_id"]) == ("finalizing", "shopping", None)
        assert db_session.query(Order).count() == 0
        ready(client, cabinet, headers, session)
        assert lifecycle(ws)["status"] == "pending_checkout"
        assert lifecycle(ws)["status"] == "pending_checkout"
        response = finalize(client, headers, session["id"])
        assert response.status_code == 201, response.text
        created = lifecycle(ws)
        assert created["status"] == "pending_checkout"
        assert created["order_id"] == response.json()["order"]["id"]
        assert created["payment_status"] == "unpaid"
        if auto_pay:
            processing = lifecycle(ws)
            assert processing["status"] == "payment_processing"
            assert processing["session_status"] == "pending_checkout"
        result = lifecycle(ws)
        assert result["status"] == outcome
        assert result["final_amount"] == "12000.00"
        assert result["order_code"] == result["order"]["order_code"]
        if outcome == "payment_failed":
            assert result["payment_status"] == "unpaid"
            assert result["failure_code"] == "insufficient_balance"
            assert result["failure_reason"] == "Insufficient wallet balance."
            assert result["session_status"] == "pending_checkout"
        elif outcome == "completed":
            assert result["session_status"] == "completed"
            assert result["payment_status"] == "paid"
            assert "SESSION_COMPLETED" in caplog.text
        retry = finalize(client, headers, session["id"])
        assert retry.status_code == 201
        assert retry.json()["order"]["id"] == result["order_id"]
        db_session.expire_all()
        assert db_session.query(Order).count() == 1
        assert db_session.query(PaymentAttempt).count() == (1 if auto_pay else 0)
        assert db_session.query(WalletTransaction).filter_by(transaction_type=WalletTransactionType.PURCHASE).count() == (1 if outcome == "completed" else 0)
    # A new connection and REST fallback both reconstruct from durable state.
    with client.websocket_connect(path) as ws:
        assert authenticate(ws, user)["status"] == outcome
    fallback = client.get(f"/api/v1/sessions/{session['id']}/lifecycle", headers=auth_headers(str(user.id)))
    assert fallback.status_code == 200
    assert fallback.json()["status"] == outcome
    stranger = user_factory()
    assert client.get(f"/api/v1/sessions/{session['id']}/lifecycle", headers=auth_headers(str(stranger.id))).status_code == 403
    assert "SESSION_STATUS_BROADCAST" in caplog.text
    if outcome == "payment_failed":
        assert "PAYMENT_FAILED" in caplog.text
        topup_wallet(client, str(user.id), "50000", "life-topup-retry")
        with client.websocket_connect(path) as ws:
            assert authenticate(ws, user)["status"] == "payment_failed"
            payment_path = f"/api/v1/payments/orders/{result['order_id']}/pay"
            payment_headers = {**auth_headers(str(user.id)), "Idempotency-Key": "life-pay-retry"}
            paid = client.post(payment_path, headers=payment_headers, json={})
            assert paid.status_code == 200, paid.text
            assert lifecycle(ws)["status"] == "payment_processing"
            assert lifecycle(ws)["status"] == "completed"
            assert client.post(payment_path, headers=payment_headers, json={}).json()["transaction"]["id"] == paid.json()["transaction"]["id"]


@pytest.mark.parametrize("resume_auto_pay", [False, True])
def test_restart_after_order_commit_before_finalize_ack_recovers_once(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session, monkeypatch, resume_auto_pay,
):
    cabinet, user, headers, session = prepare(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session)
    ready(client, cabinet, headers, session)
    first = finalize(client, headers, session["id"], key="crashed-finalize")
    assert first.status_code == 201, first.text
    record = db_session.query(IdempotencyKey).filter_by(key="crashed-finalize").one()
    record.status, record.response_body = IdempotencyKeyStatus.PROCESSING, None
    db_session.commit()
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", resume_auto_pay)
    recovered = finalize(client, headers, session["id"], key="crashed-finalize")
    assert recovered.status_code == 201, recovered.text
    assert recovered.json()["order"]["id"] == first.json()["order"]["id"]
    assert recovered.json()["session"]["status"] == ("completed" if resume_auto_pay else "pending_checkout")
    assert db_session.query(Order).count() == 1
    assert db_session.query(PaymentAttempt).count() == (1 if resume_auto_pay else 0)
    assert finalize(client, headers, session["id"], key="crashed-finalize").status_code == 201


def test_restart_during_processing_payment_and_after_payment_commit_recovers_once(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session,
):
    cabinet, user, headers, session = prepare(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session)
    ready(client, cabinet, headers, session)
    order = finalize(client, headers, session["id"]).json()["order"]
    wallet = db_session.query(Wallet).filter_by(user_id=user.id).one()
    path = f"/api/v1/payments/orders/{order['id']}/pay"
    payload = {"description": "resume interrupted payment"}
    record = IdempotencyKey(key="crashed-payment", request_method="POST", request_path=path,
        request_hash=IdempotencyService.hash_request_body(PaymentRequest(**payload)), status=IdempotencyKeyStatus.PROCESSING)
    db_session.add_all([record, PaymentAttempt(order_id=UUID(order["id"]), user_id=user.id,
        wallet_id=wallet.id, idempotency_key="crashed-payment", amount=12000, currency="VND",
        status=PaymentAttemptStatus.PROCESSING)])
    db_session.commit()
    ws_path = f"/api/v1/ws/sessions/{session['id']}/temp-cart"
    with client.websocket_connect(ws_path) as ws:
        assert authenticate(ws, user)["status"] == "payment_processing"
        payment_headers = {**auth_headers(str(user.id)), "Idempotency-Key": "crashed-payment"}
        paid = client.post(path, headers=payment_headers, json=payload)
        assert paid.status_code == 200, paid.text
        assert lifecycle(ws)["status"] == "payment_processing"
        assert lifecycle(ws)["status"] == "completed"
    db_session.refresh(record)
    record.status, record.response_body = IdempotencyKeyStatus.PROCESSING, None
    db_session.commit()
    replay = client.post(path, headers=payment_headers, json=payload)
    assert replay.status_code == 200, replay.text
    assert replay.json()["transaction"]["id"] == paid.json()["transaction"]["id"]
    db_session.expire_all()
    assert db_session.query(PaymentAttempt).count() == 1
    assert db_session.query(WalletTransaction).filter_by(transaction_type=WalletTransactionType.PURCHASE).count() == 1
    assert db_session.query(Wallet).one().balance == 88000


def test_unresolved_physical_evidence_blocks_finalize_and_never_completes_empty_cart(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session,
):
    cabinet, user, headers, session = prepare(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session)
    response = client.post("/api/v1/device-events", headers={**headers, "Idempotency-Key": "unsafe-close"}, json={
        "cabinet_id": str(cabinet.id), "session_id": session["id"], "device_code": cabinet.device_code,
        "device_type": "raspberry_pi", "event_type": "door_closed", "payload_json": {"empty_cart": True, "uncertain_events": 1},
    })
    assert response.status_code == 201
    send_device_event(client, str(cabinet.id), session["id"], "cart_ready", headers)
    blocked = finalize(client, headers, session["id"])
    assert blocked.status_code == 409
    assert "Unresolved physical" in blocked.json()["detail"]
    db_session.expire_all()
    assert db_session.get(ShoppingSession, UUID(session["id"])).status == ShoppingSessionStatus.PENDING_CHECKOUT
    assert db_session.query(Order).count() == 0


def test_lifecycle_reads_committed_payment_instead_of_stale_orm_objects(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session,
):
    cabinet, user, headers, session = prepare(client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session)
    ready(client, cabinet, headers, session)
    order = finalize(client, headers, session["id"]).json()["order"]
    service = SessionLifecycleService(db_session)
    before = service.get(UUID(session["id"]))
    assert before.status == "pending_checkout"
    paid = client.post(f"/api/v1/payments/orders/{order['id']}/pay", json={},
                      headers={**auth_headers(str(user.id)), "Idempotency-Key": "pay-stale-read"})
    assert paid.status_code == 200, paid.text
    after = service.get(UUID(session["id"]))
    assert after.status == "completed"
    assert after.payment_status == "paid"
