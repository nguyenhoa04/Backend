"""Real wallet ledger and auth, with mocked payOS requests and signed webhooks."""
import copy
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import PayosGatewayError
from app.models.order import Order
from app.models.payos_payment import PayosPayment
from app.models.payos_topup import PayosTopup, PayosTopupStatus as State
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.services.payos_service import PayosService
from app.services.payos_topup_service import PayosTopupService
from app.services.wallet_service import WalletService
from test_orders_payments import auth_headers
from test_payos_payments import payos_setup, _signed_webhook, _webhook_data
from test_session_finalization import checkout_case
from test_partial_settlement import partial_case
from test_wallet_balance_guard import copy_test_database
from test_settlement_pi_compatibility import prepare, connect, restart, release_safely
from edge.pi_gateway.tests.test_checkout import pipeline


PATH = "/api/v1/wallets/me/topups/payos"


@pytest.fixture
def topup_case(client, db_session, user_factory, payos_setup, monkeypatch):
    user = user_factory()
    wallet = WalletService(db_session).create_wallet(user.id)
    headers = auth_headers(str(user.id))
    monkeypatch.setattr(settings, "MOCK_WALLET_TOPUP_ENABLED", False)
    return SimpleNamespace(client=client, db=db_session, user=user, wallet=wallet,
                           sdk=payos_setup, headers=headers)


def create(c, amount=50000, key="funding-1", description=None):
    return c.client.post(PATH, headers={**c.headers, "Idempotency-Key": key},
        json={"amount": amount, "description": description})


def webhook(c, payment, **changes):
    payload = _signed_webhook(c.sdk.client, {**_webhook_data({**payment,
        "account_number": payment.get("account_number") or "000000000001"}), **changes})
    return c.client.post("/api/v1/payments/payos/webhook", content=json.dumps(payload))


def test_request_qr_then_signed_webhook_credits_once(topup_case):
    c = topup_case
    first = create(c)
    assert first.status_code == 200, first.text
    payment = first.json()
    assert payment["status"] == "PENDING" and not payment["credited"]
    assert payment["qr_code"] and payment["checkout_url"]
    assert payment["payos_order_code"] >= 2147483648 and len(payment["description"]) <= 9
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 0 and not list(c.db.scalars(select(WalletTransaction)))
    assert create(c).json()["id"] == payment["id"]
    assert len(c.sdk.requests.created) == 1
    for _ in range(3):
        assert webhook(c, payment).status_code == 200
    result = c.client.get(PATH + "/" + payment["id"], headers=c.headers).json()
    assert result["status"] == "CREDITED" and result["credited"]
    assert Decimal(result["wallet_balance_after"]) == 50000 and result["debt_applied"] == 0
    assert type(result["wallet_balance_after"]) is int
    assert create(c).json()["wallet_transaction_id"] == result["wallet_transaction_id"]
    c.db.expire_all()
    transaction = c.db.scalars(select(WalletTransaction)).one()
    assert transaction.transaction_type == WalletTransactionType.TOPUP
    assert transaction.reference_id == UUID(payment["id"]) and transaction.reference_type == "payos_topup"
    assert transaction.metadata_json["source"] == "payos_topup"
    assert c.wallet.balance == 50000 and WalletService(c.db).reconcile_wallet(c.wallet.id).mismatch_count == 0


@pytest.mark.parametrize("path", ["return", "cancel"])
def test_checkout_redirect_is_informational_and_cannot_credit_wallet(topup_case, path):
    c = topup_case
    payment = create(c).json()
    response = c.client.get(f"/api/v1/payments/payos/{path}", params={
        "status": "PAID", "code": "00", "cancel": "false",
        "orderCode": payment["payos_order_code"], "id": payment["payment_link_id"],
    })
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert "Hãy mở lại ứng dụng" in response.text
    c.db.expire_all()
    assert c.wallet.balance == 0
    assert c.db.get(PayosTopup, UUID(payment["id"])).status == State.PENDING
    assert not list(c.db.scalars(select(WalletTransaction)))


@pytest.mark.parametrize("changes", [{"amount": 1000}, {"amount": 51000}, {"currency": "USD"}, {"code": "01"}])
def test_bad_payment_does_not_credit(topup_case, changes):
    c = topup_case
    payment = create(c).json()
    assert webhook(c, payment, **changes).status_code == 200
    c.db.expire_all()
    assert c.wallet.balance == 0 and not list(c.db.scalars(select(WalletTransaction)))
    assert not c.db.get(PayosTopup, UUID(payment["id"])).credited


def test_invalid_signature_and_foreign_link_do_not_credit(topup_case):
    c = topup_case
    payment = create(c).json()
    payload = _signed_webhook(c.sdk.client, _webhook_data(payment))
    payload["signature"] = "invalid"
    assert c.client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 400
    assert webhook(c, payment, paymentLinkId="another-link").status_code == 400
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 0


@pytest.mark.parametrize("amount", [0, -1, 1999, 2147483648, True, 2000.1, "50000"])
def test_amount_must_be_strict_whole_vnd_within_limits(topup_case, amount):
    assert create(topup_case, amount).status_code == 422
    assert not topup_case.sdk.requests.created


def test_mock_api_and_client_claims_cannot_mint_money(topup_case, monkeypatch):
    c = topup_case
    response = c.client.post(f"/api/v1/wallets/users/{c.user.id}/topup", headers={**c.headers,
        "Idempotency-Key": "mint"}, json={"amount": "50000"})
    assert response.status_code == 403
    monkeypatch.setattr(settings, "MOCK_WALLET_TOPUP_ENABLED", True)
    monkeypatch.setattr(settings, "PAYOS_SANDBOX", False)
    assert c.client.post(f"/api/v1/wallets/users/{c.user.id}/topup", headers={**c.headers,
        "Idempotency-Key": "mint2"}, json={"amount": "50000"}).status_code == 403
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 0


def test_missing_auth_foreign_owner_and_conflicting_retry(topup_case, user_factory):
    c = topup_case
    assert c.client.post(PATH, json={"amount": 50000}, headers={"Idempotency-Key": "guest"}).status_code == 401
    payment = create(c).json()
    other = auth_headers(str(user_factory().id))
    assert c.client.get(PATH + "/" + payment["id"], headers=other).status_code == 403
    assert c.client.post(PATH + "/" + payment["id"] + "/cancel", json={}, headers=other).status_code == 403
    assert create(c, amount=100000).status_code == 409
    assert create(c, key="another").status_code == 409
    assert c.client.get(PATH + "/pending", headers=c.headers).json()["topup"]["id"] == payment["id"]


def test_polling_recovers_missed_webhook_and_cancellation(topup_case):
    c = topup_case
    payment = create(c).json()
    c.sdk.requests.status_by_order_code[payment["payos_order_code"]] = "PAID"
    response = c.client.get(PATH + "/" + payment["id"], headers=c.headers)
    assert response.status_code == 200 and response.json()["credited"]
    assert webhook(c, payment).status_code == 200
    second = create(c, key="second").json()
    cancelled = c.client.post(PATH + "/" + second["id"] + "/cancel", json={}, headers=c.headers)
    assert cancelled.json()["status"] == "CANCELLED" and not cancelled.json()["credited"]
    assert create(c, key="third").json()["status"] == "PENDING"
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 50000


def test_create_response_loss_recovers_same_provider_code(topup_case, monkeypatch):
    c = topup_case
    original = c.sdk.requests.create
    first = True
    def lost(*args, **kwargs):
        nonlocal first
        if first:
            first = False
            original(*args, **kwargs)
        raise PayosGatewayError("mock lost response")
    monkeypatch.setattr(c.sdk.client.payment_requests, "create", lost)
    response = create(c)
    assert response.status_code == 200, response.text
    payment = response.json()
    assert payment["payment_link_id"] and payment["checkout_url"]
    assert not payment["qr_code"]  # A hosted URL is recovered, no bank QR fabricated.
    assert create(c).json()["id"] == payment["id"] and len(c.sdk.requests.created) == 1
    assert webhook(c, payment).status_code == 200
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 50000


def test_inactive_wallet_preserves_received_funds_for_retry(topup_case):
    c = topup_case
    payment = create(c).json()
    c.wallet.is_active = False
    c.db.commit()
    assert webhook(c, payment).status_code == 200
    c.db.expire_all()
    topup = c.db.get(PayosTopup, UUID(payment["id"]))
    assert topup.status == State.PAID and not topup.credited and c.wallet.balance == 0
    c.wallet.is_active = True
    c.db.commit()
    assert webhook(c, payment).status_code == 200
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 50000


def test_concurrent_webhook_and_poll_credit_only_once(topup_case, tmp_path):
    c = topup_case
    payment = create(c).json()
    engine = copy_test_database(c.db, tmp_path / "topup-race.db")
    barrier = Barrier(2)
    c.sdk.requests.status_by_order_code[payment["payos_order_code"]] = "PAID"
    payload = json.dumps(_signed_webhook(c.sdk.client, _webhook_data(payment)))
    def run(mode):
        barrier.wait(timeout=5)
        with Session(engine, expire_on_commit=False) as db:
            if mode == "webhook":
                return PayosService(db).handle_webhook(payload)
            return PayosTopupService(db).refresh(UUID(payment["id"])).credited
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run, ["webhook", "poll"]))
        with Session(engine) as db:
            assert db.get(Wallet, c.wallet.id).balance == 50000
            assert len(list(db.scalars(select(WalletTransaction)))) == 1
            assert db.get(PayosTopup, UUID(payment["id"])).credited
    finally:
        engine.dispose()


def test_funded_wallet_is_used_by_existing_close_and_auto_payment(checkout_case, payos_setup, monkeypatch):
    c = checkout_case
    db, client = c["db_session"], c["client"]
    c["wallet"].balance = Decimal(0)
    db.commit()
    headers = {**auth_headers(str(c["user"].id)), "Idempotency-Key": "fund-before-shopping"}
    response = client.post(PATH, json={"amount": 50000}, headers=headers)
    assert response.status_code == 200, response.text
    payment = response.json()
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))
    assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", True)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    assert c["product"](quantity=2).status_code == 201
    c["close"]()
    body = c["body"](quantity=2)
    final = c["final"](body)
    assert final.json()["ack_state"] == "COMPLETED" and final.json()["payment_status"] == "paid"
    assert c["final"](body).json()["ack_state"] == "COMPLETED"
    assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    db.expire_all()
    assert c["wallet"].balance == 26000
    assert db.scalar(select(Order)).payment_status.value == "paid"
    movements = list(db.scalars(select(WalletTransaction)))
    assert sorted(t.transaction_type.value for t in movements) == ["purchase", "topup"]
    assert not list(db.scalars(select(PayosPayment)))
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0


def test_late_valid_payment_after_cancel_can_credit_without_clobbering_new_request(topup_case):
    c = topup_case
    old = create(c).json()
    assert c.client.post(PATH + "/" + old["id"] + "/cancel", json={}, headers=c.headers).json()["status"] == "CANCELLED"
    new = create(c, key="new-after-cancel").json()
    assert webhook(c, old).status_code == 200
    assert webhook(c, old).status_code == 200
    c.db.expire_all()
    assert c.wallet.balance == 50000
    assert c.db.get(PayosTopup, UUID(new["id"])).status == State.PENDING
    assert webhook(c, new, reference="SECOND_TRANSFER").status_code == 200
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 100000
    assert len(list(c.db.scalars(select(WalletTransaction)))) == 2


def test_credit_commit_failure_rolls_back_and_retry_credits_once(topup_case, monkeypatch):
    c = topup_case
    payment = create(c).json()
    original = Session.commit
    published = []
    monkeypatch.setattr(WalletService, "publish_balance", lambda *args: published.append(1))
    def fail(*args):
        raise RuntimeError("mock commit failed")
    monkeypatch.setattr(Session, "commit", fail)
    with pytest.raises(RuntimeError, match="mock commit failed"):
        webhook(c, payment)
    c.db.expire_all()
    assert c.wallet.balance == 0 and not list(c.db.scalars(select(WalletTransaction)))
    assert not c.db.get(PayosTopup, UUID(payment["id"])).credited and not published
    monkeypatch.setattr(Session, "commit", original)
    assert webhook(c, payment).status_code == 200
    assert published == [1]
    c.db.refresh(c.wallet)
    assert c.wallet.balance == 50000


def test_verified_topup_repays_existing_debt_and_retains_original_purchase_receipt(partial_case, payos_setup, monkeypatch):
    c = partial_case
    receipt = c["final"](c["partial_body"]).json()
    assert receipt["debt_remaining"] == 10000
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    headers = {**auth_headers(str(c["user"].id)), "Idempotency-Key": "bank-debt-funding"}
    result = c["client"].post(PATH, headers=headers, json={"amount": 50000})
    assert result.status_code == 200, result.text
    payment = result.json()
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))
    assert c["client"].post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    credited = c["client"].get(PATH + "/" + payment["id"], headers=headers).json()
    assert credited["credited"] and credited["debt_applied"] == 10000
    assert Decimal(credited["wallet_balance_after"]) == 40000
    final = c["client"].get(f"/api/v1/sessions/{c['session'].id}/session-final", headers=c["headers"]).json()
    assert final["ack_state"] == "COMPLETED" and final["debt_remaining"] == 0
    assert final["charged"] == receipt["charged"] == 50000
    c["db_session"].expire_all()
    assert WalletService(c["db_session"]).reconcile_wallet(c["wallet"].id).mismatch_count == 0


def test_bank_funding_allows_wallet_guard_to_authorize_shopping(topup_case, cabinet_factory):
    c = topup_case
    cabinet = cabinet_factory()
    request = {"cabinet_code": cabinet.cabinet_code}
    assert c.client.post("/api/v1/sessions/request-unlock", headers=c.headers, json=request).status_code == 409
    payment = create(c).json()
    assert webhook(c, payment).status_code == 200
    result = c.client.post("/api/v1/sessions/request-unlock", headers=c.headers, json=request)
    assert result.status_code == 201, result.text


@pytest.mark.parametrize("lost_response", [False, True])
def test_bank_funding_then_gateway_auto_payment_and_ack_recovery(partial_case, pipeline, payos_setup, monkeypatch, lost_response):
    c, p = partial_case, pipeline
    db, client = c["db_session"], c["client"]
    c["wallet"].balance = Decimal(0)
    db.commit()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    response = client.post(PATH, headers={**auth_headers(str(c["user"].id)), "Idempotency-Key": "bank-then-gateway"},
        json={"amount": 100000})
    assert response.status_code == 200, response.text
    payment = response.json()
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))
    assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    controller, final = prepare(p, c, 100000)
    backend, calls = connect(p, c, lose_first_response=lost_response)
    controller._backend = backend
    if lost_response:
        assert not backend._send_queue_item(final)
        backend, replayed = connect(p, c)
        controller = restart(p, backend)
        p.queue.mark_failed(final.id, error="mock lost checkout ACK", retry_delay_seconds=0)
        assert backend._send_queue_item(p.queue.get_by_id(final.id))
        assert calls == replayed == [final.payload]
    else:
        assert backend._send_queue_item(final)
    assert backend.session_final_ack(p.session_id)["ack_state"] == "COMPLETED"
    release_safely(controller)
    assert client.post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    db.expire_all()
    assert c["wallet"].balance == 40000
    assert sorted(t.transaction_type.value for t in db.scalars(select(WalletTransaction))) == ["purchase", "topup"]
    assert not list(db.scalars(select(PayosPayment)))
    assert WalletService(db).reconcile_wallet(c["wallet"].id).mismatch_count == 0
