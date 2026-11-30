import json

import httpx

from app.core.config import settings
from app.services.payos_sandbox import (
    SANDBOX_API_KEY,
    SANDBOX_CHECKSUM_KEY,
    SANDBOX_CLIENT_ID,
    start_sandbox,
)
from tests.test_payos_payments import _create_unpaid_order


def test_sandbox_payment_link_and_webhook_settle_order(client, cabinet_factory, device_headers, monkeypatch):
    sandbox = start_sandbox(
        client_id=SANDBOX_CLIENT_ID,
        api_key=SANDBOX_API_KEY,
        checksum_key=SANDBOX_CHECKSUM_KEY,
    )
    monkeypatch.setattr(settings, "PAYOS_CLIENT_ID", SANDBOX_CLIENT_ID)
    monkeypatch.setattr(settings, "PAYOS_API_KEY", SANDBOX_API_KEY)
    monkeypatch.setattr(settings, "PAYOS_CHECKSUM_KEY", SANDBOX_CHECKSUM_KEY)
    monkeypatch.setattr(settings, "PAYOS_PARTNER_CODE", "")
    monkeypatch.setattr(settings, "PAYOS_SANDBOX", True)
    monkeypatch.setattr(settings, "PAYOS_BASE_URL", sandbox.base_url)
    monkeypatch.setattr(settings, "PAYOS_RETURN_URL", "http://127.0.0.1:8000/payos/return")
    monkeypatch.setattr(settings, "PAYOS_CANCEL_URL", "http://127.0.0.1:8000/payos/cancel")
    try:
        _, session, order = _create_unpaid_order(
            client,
            cabinet_factory,
            device_headers,
            "payos-sandbox@example.com",
            "0905000100",
            "CAB-PAYOS-SBX",
        )
        created = client.post(f"/api/v1/payments/orders/{order['id']}/payos", json={})
        assert created.status_code == 200, created.text
        payment = created.json()["payment"]
        assert payment["account_name"] == "PAYOS SANDBOX"
        assert payment["checkout_url"].startswith(f"{sandbox.base_url}/sandbox/checkout/")
        assert payment["status"] == "PENDING"

        synced = client.get(f"/api/v1/payments/orders/{order['id']}/payos")
        assert synced.status_code == 200
        assert synced.json()["status"] == "PENDING"

        simulated = httpx.post(f"{sandbox.base_url}/sandbox/payment-requests/{payment['payos_order_code']}/pay")
        assert simulated.status_code == 200
        webhook = client.post("/api/v1/payments/payos/webhook", content=json.dumps(simulated.json()))
        assert webhook.status_code == 200
        assert webhook.json()["success"] is True

        order_response = client.get(f"/api/v1/orders/{order['id']}")
        session_response = client.get(f"/api/v1/sessions/{session['id']}")
        assert order_response.json()["payment_status"] == "paid"
        assert order_response.json()["status"] == "completed"
        assert session_response.json()["status"] == "completed"
    finally:
        sandbox.close()
