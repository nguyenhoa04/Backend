import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from payos._crypto.provider import CryptoProvider

from app.services.payos_client import SANDBOX_BASE_URL


SANDBOX_CLIENT_ID = "sandbox-client"
SANDBOX_API_KEY = "sandbox-api-key"
SANDBOX_CHECKSUM_KEY = "sandbox-checksum-key"


@dataclass
class SandboxLink:
    order_code: int
    amount: int
    description: str
    return_url: str
    cancel_url: str
    payment_link_id: str
    status: str = "PENDING"
    created_at: str = ""
    expired_at: int | None = None
    cancellation_reason: str | None = None
    paid_amount: int = 0
    reference: str | None = None
    transaction_date_time: str | None = None


@dataclass
class SandboxState:
    client_id: str
    api_key: str
    checksum_key: str
    links: dict[int, SandboxLink] = field(default_factory=dict)
    crypto: CryptoProvider = field(default_factory=CryptoProvider)


@dataclass
class RunningSandbox:
    base_url: str
    server: uvicorn.Server
    thread: threading.Thread

    def close(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=3)


def create_sandbox_app(
    *,
    client_id: str = SANDBOX_CLIENT_ID,
    api_key: str = SANDBOX_API_KEY,
    checksum_key: str = SANDBOX_CHECKSUM_KEY,
) -> FastAPI:
    app = FastAPI(title="payOS local sandbox")
    app.state.payos = SandboxState(client_id=client_id, api_key=api_key, checksum_key=checksum_key)

    def state() -> SandboxState:
        return app.state.payos

    def authorize(request: Request) -> None:
        current = state()
        if request.headers.get("x-client-id") != current.client_id or request.headers.get("x-api-key") != current.api_key:
            raise HTTPException(status_code=401, detail="Unauthorized")

    def signed(data: dict) -> dict:
        signature = state().crypto.create_signature_from_object(data, state().checksum_key)
        return {"code": "00", "desc": "success", "data": data, "signature": signature}

    def failure(desc: str, code: str = "01") -> dict:
        return {"code": code, "desc": desc, "data": None, "signature": ""}

    def find_link(payment_id: str) -> SandboxLink | None:
        current = state()
        if payment_id.isdigit():
            found = current.links.get(int(payment_id))
            if found:
                return found
        return next((link for link in current.links.values() if link.payment_link_id == payment_id), None)

    def link_payload(link: SandboxLink) -> dict:
        transactions = []
        if link.reference and link.transaction_date_time:
            transactions.append(
                {
                    "reference": link.reference,
                    "amount": link.paid_amount,
                    "accountNumber": "000000000001",
                    "description": link.description,
                    "transactionDateTime": link.transaction_date_time,
                }
            )
        payload = {
            "id": link.payment_link_id,
            "orderCode": link.order_code,
            "amount": link.amount,
            "amountPaid": link.paid_amount,
            "amountRemaining": max(link.amount - link.paid_amount, 0),
            "status": link.status,
            "createdAt": link.created_at,
            "transactions": transactions,
        }
        if link.cancellation_reason:
            payload["cancellationReason"] = link.cancellation_reason
        return payload

    def webhook_payload(link: SandboxLink) -> dict:
        data = {
            "orderCode": link.order_code,
            "amount": link.amount,
            "description": link.description,
            "accountNumber": "000000000001",
            "reference": link.reference or "",
            "transactionDateTime": link.transaction_date_time or "",
            "currency": "VND",
            "paymentLinkId": link.payment_link_id,
            "code": "00",
            "desc": "Thanh cong",
            "counterAccountBankId": "",
            "counterAccountBankName": "",
            "counterAccountName": "",
            "counterAccountNumber": "",
            "virtualAccountName": "SANDBOX",
            "virtualAccountNumber": "000000000001",
        }
        signature = state().crypto.create_signature_from_object(data, state().checksum_key)
        return {"code": "00", "desc": "success", "success": True, "data": data, "signature": signature}

    @app.post("/v2/payment-requests")
    async def create_payment(request: Request) -> dict:
        authorize(request)
        body = await request.json()
        expected = state().crypto.create_signature_of_payment_request(body, state().checksum_key)
        if not expected or expected != body.get("signature"):
            return failure("Invalid signature")
        order_code = int(body["orderCode"])
        if order_code in state().links:
            return failure("orderCode already exists", "231")
        link = SandboxLink(
            order_code=order_code,
            amount=int(body["amount"]),
            description=str(body["description"]),
            return_url=str(body["returnUrl"]),
            cancel_url=str(body["cancelUrl"]),
            payment_link_id=uuid4().hex,
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            expired_at=int(body["expiredAt"]) if body.get("expiredAt") else None,
        )
        state().links[order_code] = link
        data = {
            "bin": "970422",
            "accountNumber": "000000000001",
            "accountName": "PAYOS SANDBOX",
            "amount": link.amount,
            "description": link.description,
            "orderCode": link.order_code,
            "currency": "VND",
            "paymentLinkId": link.payment_link_id,
            "status": link.status,
            "checkoutUrl": f"{str(request.base_url).rstrip('/')}/sandbox/checkout/{link.payment_link_id}",
            "qrCode": f"SANDBOX{link.order_code}",
        }
        if link.expired_at:
            data["expiredAt"] = link.expired_at
        return signed(data)

    @app.get("/v2/payment-requests/{payment_id}")
    def get_payment(payment_id: str, request: Request) -> dict:
        authorize(request)
        link = find_link(payment_id)
        if not link:
            return failure("Payment link not found", "404")
        return signed(link_payload(link))

    @app.post("/v2/payment-requests/{payment_id}/cancel")
    async def cancel_payment(payment_id: str, request: Request) -> dict:
        authorize(request)
        link = find_link(payment_id)
        if not link:
            return failure("Payment link not found", "404")
        if link.status == "PAID":
            return failure("Paid payment link cannot be cancelled")
        body = await request.json()
        reason = body.get("cancellationReason") if isinstance(body, dict) else None
        link.status = "CANCELLED"
        link.cancellation_reason = reason or "Cancelled in sandbox"
        return signed(link_payload(link))

    @app.post("/confirm-webhook")
    async def confirm_webhook(request: Request) -> dict:
        authorize(request)
        body = await request.json()
        return {
            "code": "00",
            "desc": "success",
            "data": {
                "webhookUrl": body.get("webhookUrl", ""),
                "accountName": "PAYOS SANDBOX",
                "accountNumber": "000000000001",
                "name": "Sandbox channel",
                "shortName": "SBX",
            },
        }

    @app.get("/sandbox/checkout/{payment_link_id}", response_class=HTMLResponse)
    def checkout(payment_link_id: str) -> str:
        link = find_link(payment_link_id)
        if not link:
            raise HTTPException(status_code=404, detail="Payment link not found")
        return f"""<!doctype html>
<html><body>
<h1>payOS sandbox</h1>
<p>Order {link.order_code} · {link.amount} VND · {link.status}</p>
<p>{link.description}</p>
<form method="post" action="/sandbox/payment-requests/{link.order_code}/pay">
<button type="submit">Simulate successful transfer</button>
</form>
</body></html>"""

    @app.post("/sandbox/payment-requests/{payment_id}/pay")
    def simulate_payment(payment_id: str) -> dict:
        link = find_link(payment_id)
        if not link:
            raise HTTPException(status_code=404, detail="Payment link not found")
        if link.status == "CANCELLED":
            raise HTTPException(status_code=409, detail="Payment link is cancelled")
        link.status = "PAID"
        link.paid_amount = link.amount
        link.reference = f"SBX{link.order_code}"
        link.transaction_date_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return webhook_payload(link)

    return app


def start_sandbox(
    *,
    client_id: str = SANDBOX_CLIENT_ID,
    api_key: str = SANDBOX_API_KEY,
    checksum_key: str = SANDBOX_CHECKSUM_KEY,
    port: int = 0,
) -> RunningSandbox:
    app = create_sandbox_app(client_id=client_id, api_key=api_key, checksum_key=checksum_key)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("payOS sandbox did not start")
        time.sleep(0.02)
    bound_port = server.servers[0].sockets[0].getsockname()[1]
    return RunningSandbox(base_url=f"http://127.0.0.1:{bound_port}", server=server, thread=thread)


def sandbox_base_url() -> str:
    return SANDBOX_BASE_URL
