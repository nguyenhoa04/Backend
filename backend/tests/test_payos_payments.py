import json
from types import SimpleNamespace

import pytest
from payos import PayOS
from payos.types import CreatePaymentLinkResponse, PaymentLink

from app.core.config import settings
from app.models.user import UserRole
from app.services.payos_client import build_payos_client
from test_orders_payments import create_order, create_session, create_user, create_wallet, topup_wallet, auth_headers, with_idempotency


CHECKSUM_KEY = "test-checksum-key"


class FakePaymentRequests:
    def __init__(self) -> None:
        self.created = []
        self.cancelled = []
        self.status_by_order_code: dict[int, str] = {}

    def create(self, payment_data, extra_headers=None, **kwargs):
        self.created.append(payment_data)
        return CreatePaymentLinkResponse(
            bin="970422",
            account_number="113366668888",
            account_name="DEMO ACCOUNT",
            amount=payment_data.amount,
            description=payment_data.description,
            order_code=payment_data.order_code,
            currency="VND",
            payment_link_id=f"plink-{payment_data.order_code}",
            status="PENDING",
            expired_at=payment_data.expired_at,
            checkout_url=f"https://pay.payos.vn/web/{payment_data.order_code}",
            qr_code="000201010212",
        )

    def get(self, payment_id, extra_headers=None, **kwargs):
        order_code = self._order_code_for(payment_id)
        created = next(item for item in self.created if item.order_code == order_code)
        status = self.status_by_order_code.get(order_code, "PENDING")
        amount_paid = created.amount if status == "PAID" else 0
        return PaymentLink(
            id=f"plink-{order_code}",
            order_code=order_code,
            amount=created.amount,
            amount_paid=amount_paid,
            amount_remaining=created.amount - amount_paid,
            status=status,
            created_at="2026-11-30T00:00:00.000Z",
            transactions=[],
        )

    def cancel(self, payment_id, cancellation_reason=None, extra_headers=None, **kwargs):
        order_code = self._order_code_for(payment_id)
        created = next(item for item in self.created if item.order_code == order_code)
        self.cancelled.append(payment_id)
        self.status_by_order_code[order_code] = "CANCELLED"
        return PaymentLink(
            id=f"plink-{order_code}",
            order_code=order_code,
            amount=created.amount,
            amount_paid=0,
            amount_remaining=created.amount,
            status="CANCELLED",
            created_at="2026-11-30T00:00:00.000Z",
            transactions=[],
            cancellation_reason=cancellation_reason,
        )

    def _order_code_for(self, payment_id) -> int:
        if isinstance(payment_id, int):
            return payment_id
        return int(str(payment_id).removeprefix("plink-"))


@pytest.fixture
def payos_setup(monkeypatch):
    monkeypatch.setattr(settings, "PAYOS_ENABLED", True)
    monkeypatch.setattr(settings, "ACADEMIC_DEMO_MODE", False)
    monkeypatch.setattr(settings, "PAYOS_SANDBOX", True)
    monkeypatch.setattr(settings, "PAYOS_BASE_URL", "http://127.0.0.1:8787")
    monkeypatch.setattr(settings, "PAYOS_CLIENT_ID", "client-id")
    monkeypatch.setattr(settings, "PAYOS_API_KEY", "api-key")
    monkeypatch.setattr(settings, "PAYOS_CHECKSUM_KEY", CHECKSUM_KEY)
    monkeypatch.setattr(settings, "PAYOS_PARTNER_CODE", "")
    monkeypatch.setattr(settings, "PAYOS_RETURN_URL", "https://example.com/payos/return")
    monkeypatch.setattr(settings, "PAYOS_CANCEL_URL", "https://example.com/payos/cancel")
    monkeypatch.setattr(settings, "PAYOS_DESCRIPTION_MAX_LENGTH", 25)

    client = build_payos_client()
    fake_requests = FakePaymentRequests()
    client.payment_requests.create = fake_requests.create
    client.payment_requests.get = fake_requests.get
    client.payment_requests.cancel = fake_requests.cancel
    monkeypatch.setattr("app.services.payos_service.build_payos_client", lambda: client)
    yield SimpleNamespace(client=client, requests=fake_requests)
    client.close()


def _create_unpaid_order(client, cabinet_factory, device_headers, email: str, phone: str, cabinet_code: str):
    user = create_user(client, email, phone)
    cabinet = cabinet_factory(cabinet_code=cabinet_code)
    session = create_session(client, cabinet.cabinet_code, user["id"], device_headers)
    order_response = create_order(client, session["id"], user["id"])
    assert order_response.status_code == 201
    client.headers.update(auth_headers(user["id"]))
    return user, session, order_response.json()


def _signed_webhook(client: PayOS, data: dict) -> dict:
    signature = client.crypto.create_signature_from_object(data, CHECKSUM_KEY)
    return {"code": "00", "desc": "success", "success": True, "data": data, "signature": signature}


def _webhook_data(payment: dict, *, amount: int | None = None, code: str = "00") -> dict:
    return {
        "orderCode": payment["payos_order_code"],
        "amount": payment["amount"] if amount is None else amount,
        "description": payment["description"],
        "accountNumber": payment["account_number"],
        "reference": "TF230204212323",
        "transactionDateTime": "2026-11-30 14:00:00",
        "currency": "VND",
        "paymentLinkId": payment["payment_link_id"],
        "code": code,
        "desc": "Thanh cong" if code == "00" else "That bai",
        "counterAccountBankId": "",
        "counterAccountBankName": "",
        "counterAccountName": "",
        "counterAccountNumber": "",
        "virtualAccountName": "",
        "virtualAccountNumber": "",
    }


def test_create_payos_payment_link_returns_checkout_url_and_reuses_open_link(
    client, cabinet_factory, device_headers, payos_setup
):
    _, _, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-create@example.com", "0905000001", "CAB-PAYOS-001"
    )

    first = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
    second = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})

    assert first.status_code == 200
    assert second.status_code == 200
    first_body = first.json()
    second_body = second.json()
    assert first_body["message"] == "PayOS payment link created."
    assert second_body["message"] == "Existing payOS payment link returned."
    assert first_body["payment"]["payos_order_code"] == second_body["payment"]["payos_order_code"]
    assert first_body["payment"]["checkout_url"].startswith("https://pay.payos.vn/web/")
    assert first_body["payment"]["qr_code"]
    assert first_body["payment"]["amount"] == 70000
    assert first_body["payment"]["status"] == "PENDING"
    assert len(first_body["payment"]["description"]) <= 25
    assert len(payos_setup.requests.created) == 1
    created = payos_setup.requests.created[0]
    assert created.amount == 70000
    assert created.description == first_body["payment"]["description"]
    assert created.return_url == "https://example.com/payos/return"
    assert created.cancel_url == "https://example.com/payos/cancel"
    assert created.items is not None
    assert created.items[0].name == "Coke Zero"


def test_payos_webhook_marks_order_paid_and_is_idempotent(client, cabinet_factory, device_headers, payos_setup, user_factory, auth_headers_for_user):
    _, session, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-webhook@example.com", "0905000002", "CAB-PAYOS-002"
    )
    created = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
    assert created.status_code == 200
    payment = created.json()["payment"]
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))

    first = client.post("/api/v1/payments/payos/webhook", content=json.dumps(payload))
    second = client.post("/api/v1/payments/payos/webhook", content=json.dumps(payload))
    order_response = client.get(f"/api/v1/orders/{order['id']}")
    session_response = client.get(f"/api/v1/sessions/{session['id']}")

    assert first.status_code == 200
    assert first.json()["success"] is True
    assert second.status_code == 200
    assert order_response.json()["payment_status"] == "paid"
    assert order_response.json()["status"] == "completed"
    assert session_response.json()["status"] == "completed"

    refund = client.post(f"/api/v1/payments/orders/{order['id']}/refund", json={"reason": "Too late"},
        headers=with_idempotency(auth_headers_for_user(user_factory(role=UserRole.ADMIN)), "payos-refund"))
    assert refund.status_code == 400
    assert refund.json()["detail"] == "Orders paid through payOS cannot be refunded to the internal wallet."


def test_payos_webhook_rejects_invalid_signature_and_amount_mismatch(
    client, cabinet_factory, device_headers, payos_setup
):
    _, _, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-invalid@example.com", "0905000003", "CAB-PAYOS-003"
    )
    created = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
    payment = created.json()["payment"]

    invalid = client.post(
        "/api/v1/payments/payos/webhook",
        content=json.dumps({"code": "00", "desc": "success", "success": True, "data": _webhook_data(payment), "signature": "bad"}),
    )
    mismatched_payload = _signed_webhook(payos_setup.client, _webhook_data(payment, amount=1000))
    mismatched = client.post("/api/v1/payments/payos/webhook", content=json.dumps(mismatched_payload))
    order_response = client.get(f"/api/v1/orders/{order['id']}")
    payment_response = client.get(f"/api/v1/payments/orders/{order['id']}/payos")

    assert invalid.status_code == 400
    assert mismatched.status_code == 200
    assert order_response.json()["payment_status"] == "unpaid"
    assert payment_response.json()["status"] == "AMOUNT_MISMATCH"
    assert payment_response.json()["fulfilled"] is False


def test_unknown_payos_order_code_returns_success(client, payos_setup):
    data = {
        "orderCode": 123456,
        "amount": 3000,
        "description": "VQRIO123",
        "accountNumber": "12345678",
        "reference": "TF230204212323",
        "transactionDateTime": "2023-02-04 18:25:00",
        "currency": "VND",
        "paymentLinkId": "124c33293c43417ab7879e14c8d9eb18",
        "code": "00",
        "desc": "Thanh cong",
    }
    response = client.post(
        "/api/v1/payments/payos/webhook",
        content=json.dumps(_signed_webhook(payos_setup.client, data)),
    )
    assert response.status_code == 200
    assert response.json()["success"] is True


def test_open_payos_link_blocks_wallet_payment_until_cancelled(
    client, cabinet_factory, device_headers, payos_setup
):
    user, _, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-wallet@example.com", "0905000004", "CAB-PAYOS-004"
    )
    topup_wallet(client, user["id"], "100000.00")
    created = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
    assert created.status_code == 200

    blocked = client.post(f"/api/v1/payments/orders/{order['id']}/pay", json={"description": "Wallet"}, headers={"Idempotency-Key": "wallet-after-payos"})
    cancelled = client.post(
        f"/api/v1/payments/orders/{order['id']}/payos/cancel",
        json={"cancellation_reason": "Paying with wallet"},
    )
    paid = client.post(f"/api/v1/payments/orders/{order['id']}/pay", json={"description": "Wallet"}, headers={"Idempotency-Key": "wallet-after-cancel"})

    assert blocked.status_code == 409
    assert cancelled.status_code == 200
    assert cancelled.json()["payment"]["status"] == "CANCELLED"
    assert paid.status_code == 200
    assert paid.json()["order"]["payment_status"] == "paid"
    assert payos_setup.requests.cancelled


def test_payos_status_sync_settles_a_paid_link(client, cabinet_factory, device_headers, payos_setup):
    _, session, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-sync@example.com", "0905000005", "CAB-PAYOS-005"
    )
    created = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
    order_code = created.json()["payment"]["payos_order_code"]
    payos_setup.requests.status_by_order_code[order_code] = "PAID"

    synced = client.get(f"/api/v1/payments/orders/{order['id']}/payos")
    session_response = client.get(f"/api/v1/sessions/{session['id']}")

    assert synced.status_code == 200
    assert synced.json()["status"] == "PAID"
    assert synced.json()["fulfilled"] is True
    assert session_response.json()["status"] == "completed"


def test_payos_is_unavailable_without_credentials(client, cabinet_factory, device_headers, monkeypatch):
    monkeypatch.setattr(settings, "PAYOS_ENABLED", True)
    # The fixture funds unlock through the explicitly enabled mock endpoint.
    # Keep this configuration-error test in sandbox mode; live mode forbids it.
    monkeypatch.setattr(settings, "PAYOS_SANDBOX", True)
    monkeypatch.setattr(settings, "PAYOS_CLIENT_ID", "")
    monkeypatch.setattr(settings, "PAYOS_API_KEY", "")
    monkeypatch.setattr(settings, "PAYOS_CHECKSUM_KEY", "")
    _, _, order = _create_unpaid_order(
        client, cabinet_factory, device_headers, "payos-config@example.com", "0905000006", "CAB-PAYOS-006"
    )

    response = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})

    assert response.status_code == 503
    assert "checksum key" in response.json()["detail"]
