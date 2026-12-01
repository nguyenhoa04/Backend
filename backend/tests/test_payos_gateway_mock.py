"""Real gateway durable ACK/restart behavior against mocked PayOS and FastAPI."""
import json
import time

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.debt import Debt
from app.models.order import Order
from app.models.payos_payment import PayosPayment
from app.models.wallet_transaction import WalletTransaction
from test_orders_payments import auth_headers
from test_payos_payments import payos_setup, _signed_webhook, _webhook_data
from test_partial_settlement import partial_case
from test_session_finalization import checkout_case
from test_settlement_pi_compatibility import prepare, connect, restart, release_safely
from edge.pi_gateway.tests.test_checkout import pipeline


@pytest.mark.parametrize("lost_response", [False, True])
def test_gateway_waits_for_payos_ack_and_recovers_after_restart(
        partial_case, pipeline, payos_setup, monkeypatch, lost_response):
    c, p = partial_case, pipeline
    monkeypatch.setattr(settings, "AUTO_PAY_ON_FINALIZE", False)
    controller, final = prepare(p, c, 50000)
    backend, calls = connect(p, c, lose_first_response=lost_response)
    controller._backend = backend
    assert backend._send_queue_item(final) is not lost_response
    if not lost_response:
        # This test refreshes settlement explicitly below. Avoid an extra HTTP
        # thread sharing the fixture's single SQLite StaticPool connection.
        backend._settlement_last_poll[p.session_id] = time.monotonic()
        assert backend.session_final_ack(p.session_id)["ack_state"] == "PAYMENT_REQUIRED"
        controller._hardware.door_state = "closed"
        controller._hardware.lock_state = "locked"
        controller._maybe_finalize_session()
        assert controller.session is not None
    db = c["db_session"]
    order = db.scalar(select(Order))
    created = c["client"].post(f"/api/v1/payments/orders/{order.id}/payos", json={},
        headers=auth_headers(str(c["user"].id)))
    assert created.status_code == 200, created.text
    payment = created.json()["payment"]
    payload = _signed_webhook(payos_setup.client, _webhook_data(payment))
    assert c["client"].post("/api/v1/payments/payos/webhook", json=payload).status_code == 200
    if lost_response:
        backend, replayed = connect(p, c)
        controller = restart(p, backend)
        p.queue.mark_failed(final.id, error="mock ACK loss/restart", retry_delay_seconds=0)
        assert backend._send_queue_item(p.queue.get_by_id(final.id))
        assert calls == replayed == [final.payload]
    else:
        backend._refresh_settlement(p.session_id, final.id)
    ack = backend.session_final_ack(p.session_id)
    assert ack["ack_state"] == "COMPLETED" and ack["payment_method"] == "payos"
    assert ack["external_paid"] == ack["total"] == 60000 and ack["charged"] == 0
    release_safely(controller)
    assert p.queue.get_by_id(final.id).payload == final.payload
    db.expire_all()
    assert db.scalar(select(PayosPayment)).fulfilled
    assert not list(db.scalars(select(WalletTransaction))) and not list(db.scalars(select(Debt)))
