from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import create_access_token
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.models.shopping_session import ShoppingSession
from app.models.wallet import Wallet


@pytest.fixture
def unlock_case(client, db_session, user_factory, cabinet_factory, device_headers_for_cabinet):
    user = user_factory()
    cabinet = cabinet_factory()
    token = QrAccessToken(user_id=user.id, cabinet_id=cabinet.id, token=uuid4().hex,
                         expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    db_session.add(token)
    db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(str(user.id))}"}
    def unlock(flow):
        if flow == "static":
            return client.post("/api/v1/sessions/request-unlock", headers=headers,
                               json={"cabinet_code": cabinet.cabinet_code})
        return client.post("/api/v1/sessions/from-qr",
            headers={**device_headers_for_cabinet(cabinet), "Idempotency-Key": str(uuid4())},
            json={"cabinet_code": cabinet.cabinet_code, "token": token.token})
    def fund(amount):
        wallet = Wallet(user_id=user.id, balance=Decimal(amount), currency="VND")
        db_session.add(wallet)
        db_session.commit()
        return wallet
    return locals()


@pytest.mark.parametrize("flow", ["static", "dynamic"])
@pytest.mark.parametrize("balance", [0, 49999, 50000, 50001, 100000])
def test_unlock_balance_boundaries(unlock_case, flow, balance):
    c = unlock_case
    c["fund"](balance)
    response = c["unlock"](flow)
    db = c["db_session"]
    db.expire_all()
    if balance < 50000:
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["code"] == "INSUFFICIENT_BALANCE_TO_UNLOCK"
        assert Decimal(error["details"]["balance"]) == balance
        assert Decimal(error["details"]["required"]) == 50000
        assert not list(db.scalars(select(ShoppingSession)))
        assert db.get(QrAccessToken, c["token"].id).status == QrAccessTokenStatus.VALID
    else:
        assert response.status_code == 201, response.text
        assert len(list(db.scalars(select(ShoppingSession)))) == 1
        assert db.get(QrAccessToken, c["token"].id).status.value == ("used" if flow == "dynamic" else "valid")


@pytest.mark.parametrize("flow", ["static", "dynamic"])
def test_missing_wallet_never_authorizes_or_consumes_qr(unlock_case, flow):
    c = unlock_case
    response = c["unlock"](flow)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "WALLET_NOT_FOUND"
    c["db_session"].expire_all()
    assert not list(c["db_session"].scalars(select(ShoppingSession)))
    assert c["token"].status == QrAccessTokenStatus.VALID


@pytest.mark.parametrize("flow", ["static", "dynamic"])
@pytest.mark.parametrize("status,payment,amount,blocked", [
    (OrderStatus.CONFIRMED, OrderPaymentStatus.UNPAID, 10000, True),
    (OrderStatus.CONFIRMED, OrderPaymentStatus.FAILED, 10000, True),
    (OrderStatus.COMPLETED, OrderPaymentStatus.UNPAID, 10000, True),
    (OrderStatus.CANCELLED, OrderPaymentStatus.UNPAID, 10000, False),
    (OrderStatus.COMPLETED, OrderPaymentStatus.PAID, 10000, False),
    (OrderStatus.CANCELLED, OrderPaymentStatus.REFUNDED, 10000, False),
    (OrderStatus.DRAFT, OrderPaymentStatus.UNPAID, 10000, False),
    (OrderStatus.CONFIRMED, OrderPaymentStatus.UNPAID, 0, False),
])
def test_actual_unpaid_order_policy(unlock_case, flow, status, payment, amount, blocked):
    c = unlock_case
    c["fund"](100000)
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}", status=status,
                  payment_status=payment, subtotal_amount=amount, final_amount=amount, currency="VND")
    c["db_session"].add(order)
    c["db_session"].commit()
    response = c["unlock"](flow)
    assert response.status_code == (409 if blocked else 201), response.text
    if blocked:
        assert response.json()["error"]["code"] == "UNPAID_ORDER_EXISTS"
        assert response.json()["error"]["details"]["order_id"] == str(order.id)
        c["db_session"].expire_all()
        assert not list(c["db_session"].scalars(select(ShoppingSession)))
        assert c["token"].status == QrAccessTokenStatus.VALID


@pytest.mark.parametrize("flow", ["static", "dynamic"])
def test_topup_allows_same_unconsumed_qr_and_configuration_is_respected(unlock_case, flow, monkeypatch):
    c = unlock_case
    c["fund"](50000)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 60000)
    assert c["unlock"](flow).status_code == 409
    response = c["client"].post(f"/api/v1/wallets/users/{c['user'].id}/topup",
        headers={**c["headers"], "Idempotency-Key": "threshold-topup"}, json={"amount": "10000"})
    assert response.status_code == 200
    assert c["unlock"](flow).status_code == 201
    assert c["unlock"]("static").status_code == 409


def copy_test_database(db, path):
    import sqlite3
    from sqlalchemy import create_engine
    db.commit()
    with sqlite3.connect(path) as destination:
        db.connection().connection.driver_connection.backup(destination)
    db.rollback()
    return create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 10})


@pytest.mark.parametrize("same_user", [True, False])
@pytest.mark.parametrize("flows", [("static", "static"), ("static", "dynamic"), ("dynamic", "dynamic")])
def test_concurrent_unlocks_enforce_one_session(unlock_case, user_factory, cabinet_factory, tmp_path, same_user, flows):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import Session
    from app.core.exceptions import ConflictError
    from app.services.shopping_session_service import ShoppingSessionService
    from app.schemas.session import ShoppingSessionCreate
    c = unlock_case
    c["fund"](100000)
    if same_user:
        pairs = [(c["user"].id, c["cabinet"].cabinet_code), (c["user"].id, cabinet_factory().cabinet_code)]
    else:
        other = user_factory()
        c["db_session"].add(Wallet(user_id=other.id, balance=100000, currency="VND"))
        c["db_session"].commit()
        pairs = [(c["user"].id, c["cabinet"].cabinet_code), (other.id, c["cabinet"].cabinet_code)]
    requests = []
    for pair, flow in zip(pairs, flows):
        cabinet = c["db_session"].scalar(select(type(c["cabinet"])).where(
            type(c["cabinet"]).cabinet_code == pair[1]))
        token = QrAccessToken(user_id=pair[0], cabinet_id=cabinet.id, token=uuid4().hex,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
        c["db_session"].add(token)
        requests.append((pair, flow, token.token))
    c["db_session"].commit()
    engine = copy_test_database(c["db_session"], tmp_path / "unlock.db")
    barrier = Barrier(2)
    def run(request):
        pair, flow, token = request
        with Session(engine) as db:
            barrier.wait()
            try:
                service = ShoppingSessionService(db)
                if flow == "static":
                    service.request_unlock_for_cabinet(pair[1], pair[0])
                else:
                    service.create_session_from_valid_token(ShoppingSessionCreate(token=token, cabinet_code=pair[1]))
                return "authorized"
            except ConflictError:
                db.rollback()
                return "conflict"
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(run, requests)) == ["authorized", "conflict"]
        with Session(engine) as db:
            assert len(list(db.scalars(select(ShoppingSession)))) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("flow", ["static", "dynamic"])
@pytest.mark.parametrize("status", ["OPEN", "PARTIALLY_PAID", "WRITTEN_OFF"])
@pytest.mark.parametrize("enabled", [True, False])
def test_outstanding_and_written_off_debt_blocks_unlock(unlock_case, monkeypatch, flow, status, enabled):
    from datetime import datetime, timezone
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus
    from app.services.debt_service import DebtStatus

    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    c["fund"](100000)
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.PARTIALLY_PAID,
        subtotal_amount=Decimal(60000), final_amount=Decimal(60000), currency="VND")
    c["db_session"].add(order)
    c["db_session"].flush()
    debt = Debt(user_id=c["user"].id, order_id=order.id, original_amount=10000,
        remaining_amount=5000 if status == "PARTIALLY_PAID" else 10000,
        status=DebtStatus(status), written_off_at=datetime.now(timezone.utc) if status == "WRITTEN_OFF" else None)
    c["db_session"].add(debt)
    c["db_session"].commit()

    response = c["unlock"](flow)
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "UNPAID_ORDER_EXISTS"
    assert "OUTSTANDING_DEBT" in error["details"]["blockers"]
    assert error["details"]["debt_total"] == debt.remaining_amount
    assert error["details"]["wallet_balance"] == 100000
    assert error["details"]["minimum_balance"] == settings.MIN_WALLET_BALANCE_TO_UNLOCK
    assert error["details"]["required_topup"] == debt.remaining_amount
    c["db_session"].expire_all()
    assert not list(c["db_session"].scalars(select(ShoppingSession)))
    if flow == "dynamic":
        assert c["db_session"].get(QrAccessToken, c["token"].id).status == QrAccessTokenStatus.VALID


def test_debt_only_guard_remains_enforced_with_legacy_feature_flag(unlock_case, monkeypatch):
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus

    c = unlock_case
    c["fund"](100000)
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.COMPLETED, payment_status=OrderPaymentStatus.PAID,
        subtotal_amount=Decimal(10000), final_amount=Decimal(10000), currency="VND")
    c["db_session"].add(order)
    c["db_session"].flush()
    c["db_session"].add(Debt(user_id=c["user"].id, order_id=order.id,
        original_amount=10000, remaining_amount=10000, status="OPEN"))
    c["db_session"].commit()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    response = c["unlock"]("static")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OUTSTANDING_DEBT"
    assert response.json()["error"]["details"]["blockers"] == ["OUTSTANDING_DEBT"]
    assert c["db_session"].scalar(select(ShoppingSession)) is None


def test_concurrent_debt_blocked_unlock_requests_never_authorize(unlock_case, monkeypatch, cabinet_factory, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.orm import Session
    from app.core.exceptions import UnlockValidationError
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus
    from app.services.shopping_session_service import ShoppingSessionService

    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    c["fund"](100000)
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.PARTIALLY_PAID,
        subtotal_amount=Decimal(10000), final_amount=Decimal(10000), currency="VND")
    c["db_session"].add(order)
    c["db_session"].flush()
    c["db_session"].add(Debt(user_id=c["user"].id, order_id=order.id,
        original_amount=10000, remaining_amount=10000, status="WRITTEN_OFF",
        written_off_at=datetime.now(timezone.utc)))
    second_cabinet = cabinet_factory()
    c["db_session"].commit()
    engine = copy_test_database(c["db_session"], tmp_path / "debt-concurrent.db")
    barrier = Barrier(2)

    def request(cabinet_code):
        with Session(engine) as db:
            barrier.wait()
            try:
                ShoppingSessionService(db).request_unlock_for_cabinet(cabinet_code, c["user"].id)
                return "authorized"
            except UnlockValidationError as exc:
                db.rollback()
                return exc.code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(request, [c["cabinet"].cabinet_code, second_cabinet.cabinet_code]))
        assert results == ["UNPAID_ORDER_EXISTS", "UNPAID_ORDER_EXISTS"]
        with Session(engine) as db:
            assert db.scalar(select(ShoppingSession).limit(1)) is None
    finally:
        engine.dispose()


def test_debt_api_topup_sequence_terms_and_repayment_access(unlock_case, monkeypatch):
    from datetime import datetime, timezone
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus
    from app.models.verified_terms import TermsConsentEvidence

    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 20000)
    wallet = c["fund"](0)
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.UNPAID,
        subtotal_amount=Decimal(10000), final_amount=Decimal(10000), wallet_id=wallet.id, currency="VND")
    c["db_session"].add(order)
    c["db_session"].flush()
    c["db_session"].add(Debt(user_id=c["user"].id, order_id=order.id,
        original_amount=10000, remaining_amount=10000, status="OPEN"))
    c["db_session"].commit()

    summary = c["client"].get("/api/v1/debts/summary", headers=c["headers"])
    assert summary.status_code == 200, summary.text
    assert summary.json()["outstanding_debt_total"] == 10000
    assert summary.json()["required_topup"] == 30000
    assert not summary.json()["purchase_eligible"]
    assert "outstanding_debt" in summary.json()["eligibility_reasons"]
    assert c["unlock"]("static").json()["error"]["details"]["required_topup"] == 30000

    # A purchase restriction must not lock the customer out of login or top-up.
    from app.core.security import create_password_hash
    c["user"].password_hash = create_password_hash("test-password")
    c["db_session"].commit()
    login = c["client"].post("/api/v1/auth/login", json={
        "email": c["user"].email, "password": "test-password",
    })
    assert login.status_code == 200, login.text

    def topup(amount, key):
        return c["client"].post(f"/api/v1/wallets/users/{c['user'].id}/topup",
            headers={**c["headers"], "Idempotency-Key": key}, json={"amount": str(amount)})

    assert topup(10000, "guard-repay-10").status_code == 200
    summary = c["client"].get("/api/v1/debts/summary", headers=c["headers"]).json()
    assert summary["outstanding_debt_total"] == 0 and summary["wallet_balance"] == 0
    assert summary["required_topup"] == 20000 and "insufficient_balance" in summary["eligibility_reasons"]
    history = c["client"].get("/api/v1/debts/repayments", headers=c["headers"])
    assert history.status_code == 200 and history.json()["total"] == 1
    assert history.json()["items"][0]["amount"] == 10000
    debt_id = history.json()["items"][0]["debt_id"]
    detail = c["client"].get(f"/api/v1/debts/{debt_id}", headers=c["headers"])
    assert detail.status_code == 200 and detail.json()["status"] == "PAID"
    assert detail.json()["repayments"][0]["wallet_transaction_id"] == history.json()["items"][0]["wallet_transaction_id"]

    assert topup(20000, "guard-repay-20").status_code == 200
    before_terms = c["unlock"]("static")
    assert before_terms.status_code == 409 and before_terms.json()["error"]["code"] == "TERMS_ACCEPTANCE_REQUIRED"
    from terms_fixtures import publish_test_terms, TEST_CONTENT
    publish_test_terms(c["db_session"])
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    terms = c["client"].get("/api/v1/terms/current")
    assert terms.status_code == 200 and terms.json()["acceptance_required_for_purchase"]
    accepted = c["client"].post("/api/v1/terms/acceptance", headers=c["headers"],
        json={"terms_version": terms.json()["terms_version"], "displayed_content_hash": terms.json()["document_sha256"]})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["accepted_at"] and accepted.json()["acceptance_source"] == "api"
    assert c["unlock"]("static").status_code == 201
    assert c["db_session"].scalar(select(TermsConsentEvidence).where(TermsConsentEvidence.user_id == c["user"].id))


def test_terms_acceptance_is_required_for_order_creation_only_when_enabled(unlock_case, monkeypatch):
    from app.models.shopping_session import ShoppingSessionStatus

    c = unlock_case
    c["fund"](100000)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    session = ShoppingSession(user_id=c["user"].id, cabinet_id=c["cabinet"].id,
        session_code=f"SES-{uuid4().hex[:12]}", status=ShoppingSessionStatus.AUTHORIZED)
    c["db_session"].add(session)
    c["db_session"].commit()
    payload = {"session_id": str(session.id), "items": [{
        "sku_snapshot": "TASK4-TEST", "product_name_snapshot": "Task 4 test item",
        "unit_price": "1000", "quantity": 1,
    }]}
    headers = {**c["headers"], "Idempotency-Key": f"terms-order-{uuid4().hex}"}
    blocked = c["client"].post("/api/v1/orders/from-session", headers=headers, json=payload)
    assert blocked.status_code == 409, blocked.text
    assert "terms" in blocked.text.lower()
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    allowed = c["client"].post("/api/v1/orders/from-session", headers=headers, json=payload)
    assert allowed.status_code == 201, allowed.text


def test_current_terms_can_be_accepted_during_registration(client, db_session, monkeypatch):
    from terms_fixtures import publish_test_terms, TEST_CONTENT, TEST_HASH
    publish_test_terms(db_session, "demo-current")
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    monkeypatch.setattr(settings, "PURCHASE_TERMS_VERSION", "demo-current")
    result = client.post("/api/v1/auth/register", json={
        "email": f"terms-{uuid4().hex[:8]}@example.com", "full_name": "Terms User",
        "password": "strong-password", "terms_version": "demo-current", "displayed_content_hash": TEST_HASH,
    })
    assert result.status_code == 201, result.text
    access = result.json()["access_token"]
    accepted = client.get("/api/v1/terms/acceptance", headers={"Authorization": f"Bearer {access}"})
    assert accepted.status_code == 200
    assert accepted.json()["accepted"] and accepted.json()["acceptance"]["terms_version"] == "demo-current"
    assert accepted.json()["acceptance"]["acceptance_source"] == "registration"


def test_owner_scoping_for_debt_details_and_repayments(unlock_case, user_factory, monkeypatch):
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus
    from app.models.wallet import Wallet

    c = unlock_case
    other = user_factory()
    other_wallet = Wallet(user_id=other.id, balance=Decimal(0), currency="VND")
    order = Order(user_id=other.id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.UNPAID,
        subtotal_amount=Decimal(10000), final_amount=Decimal(10000))
    c["db_session"].add_all([other_wallet, order])
    c["db_session"].flush()
    debt = Debt(user_id=other.id, order_id=order.id, original_amount=10000,
        remaining_amount=10000, status="OPEN")
    c["db_session"].add(debt)
    c["db_session"].commit()
    assert c["client"].get("/api/v1/debts", headers=c["headers"]).json()["total"] == 0
    assert c["client"].get(f"/api/v1/debts/{debt.id}", headers=c["headers"]).status_code == 404
    assert c["client"].get(f"/api/v1/debts/repayments?debt_id={debt.id}", headers=c["headers"]).status_code == 404


@pytest.mark.parametrize("enabled", [True, False])
def test_pending_unlock_revalidates_and_cancels_stale_authorization(unlock_case, monkeypatch, device_headers_for_cabinet, enabled):
    from app.models.debt import Debt
    from app.models.order import Order, OrderPaymentStatus, OrderStatus
    from app.models.shopping_session import ShoppingSessionStatus

    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", enabled)
    wallet = c["fund"](100000)
    from terms_fixtures import publish_test_terms, TEST_CONTENT
    publish_test_terms(c["db_session"])
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    from terms_fixtures import publish_test_terms, TEST_CONTENT
    publish_test_terms(c["db_session"])
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    terms = c["client"].get("/api/v1/terms/current").json()
    accepted = c["client"].post("/api/v1/terms/acceptance", headers=c["headers"],
        json={"terms_version": terms["terms_version"], "displayed_content_hash": terms["document_sha256"]})
    assert accepted.status_code == 200
    assert c["unlock"]("static").status_code == 201
    session = c["db_session"].scalar(select(ShoppingSession))
    order = Order(user_id=c["user"].id, order_code=f"ORD-{uuid4().hex[:12]}",
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.UNPAID,
        subtotal_amount=Decimal(10000), final_amount=Decimal(10000))
    c["db_session"].add(order)
    c["db_session"].flush()
    c["db_session"].add(Debt(user_id=c["user"].id, order_id=order.id,
        original_amount=10000, remaining_amount=10000, status="WRITTEN_OFF",
        written_off_at=datetime.now(timezone.utc)))
    c["db_session"].commit()
    response = c["client"].get("/api/v1/device/pending-unlock",
        headers=device_headers_for_cabinet(c["cabinet"]))
    assert response.status_code == 200 and response.json() is None
    c["db_session"].expire_all()
    assert c["db_session"].get(ShoppingSession, session.id).status == ShoppingSessionStatus.CANCELLED
