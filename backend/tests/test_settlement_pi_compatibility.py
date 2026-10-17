"""Exercise unchanged Pi gate/recovery against the real Backend settlement API.

Only disposable fixture stores are used; production Pi sources are not patched.
"""
import copy
import json
import time
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.models.debt import Debt
from app.models.order import Order
from app.models.wallet_transaction import WalletTransaction
from test_partial_settlement import partial_case
from test_session_finalization import checkout_case
from edge.pi_gateway.tests.test_checkout import pipeline, result, close_with_samples, make_controller
from backend_client import BackendClient
from durable_queue import DurableQueue
from models import ShelfInventory
from session_controller import SessionController


def prepare(p, c, balance, *, review=False):
    c['wallet'].balance = Decimal(balance)
    c['db_session'].commit()
    p.session_id = str(c['session'].id)
    p.processor.start_session(p.session_id)
    p.weights['shelf_1'] = 1900.0
    p.detector.reset(p.weights)
    baseline = ShelfInventory('shelf_1', {'milo_180ml': 10}, {'milo_180ml': .99}, 1)
    p.vision.state.baseline['shelf_1'] = baseline
    p.vision.state.current['shelf_1'] = baseline
    controller, _ = make_controller(p)
    p.checkout = controller._checkout
    p.processor.commit_reconciliation([
        result(identity='interaction-1', quantity=4, delta=-760),
        result(identity='interaction-2', quantity=1, delta=-190)])
    p.detector.reset(p.checkout.expected_weights())
    close_with_samples(p)
    if review:
        p.checkout.mark_abnormal('DOOR_TAMPER')
    payload = p.checkout.advance(10.56)
    assert payload['final_status'] == ('REVIEW_REQUIRED' if review else 'FAST_FINAL')
    # Backend fixture already contains these confirmed interactions and close.
    for item in p.queue.list_all():
        if item.item_type != 'session:session_final':
            p.queue.mark_sent(item.id, status_code=201, response_json={})
    final = p.queue.list_all()[-1]
    assert final.payload == payload
    return controller, final


def connect(p, c, *, lose_first_response=False):
    calls = []
    def transport(request):
        if request.method == 'POST':
            body = json.loads(request.content)
            calls.append(copy.deepcopy(body))
            response = c['client'].post(request.url.path, headers=c['headers'], json=body)
        else:
            response = c['client'].get(request.url.path, headers=c['headers'])
        assert response.status_code == 200, response.text
        if lose_first_response and len(calls) == 1 and request.method == 'POST':
            raise httpx.ReadTimeout('response lost after Backend committed', request=request)
        return httpx.Response(response.status_code, json=response.json())
    backend = BackendClient(p.settings, queue=DurableQueue(p.shared), client=httpx.Client(
        transport=httpx.MockTransport(transport), base_url='http://backend/api/v1'))
    return backend, calls


def restart(p, backend):
    controller = SessionController(settings=p.settings,
        bridge=SimpleNamespace(send_command=lambda *args, **kwargs: True),
        backend=backend, catalog=p.catalog, edge_event_processor=p.processor,
        weight_event_detector=p.detector, shelf_vision=p.vision, final_reconciler=p.reconciler)
    # The real device recovery endpoint excludes the completed Backend session;
    # the Pi must recover its pending ACK using its own durable final instead.
    assert backend.get_active_session() is None
    controller._recover_active_session()
    return controller


def release_safely(controller):
    controller._hardware.door_state = 'unknown'
    controller._hardware.lock_state = 'unknown'
    controller._maybe_finalize_session()
    assert controller.session is not None
    controller._hardware.door_state = 'closed'
    controller._hardware.lock_state = 'locked'
    controller._checkout.confirm_lock(door_closed=True)
    controller._maybe_finalize_session()
    assert controller.session is None


@pytest.mark.parametrize('balance', [0, 50000])
@pytest.mark.parametrize('mode', ['normal', 'lost_response', 'cached_payment_required'])
def test_debt_settlement_releases_pi_gate_and_survives_restart(partial_case, pipeline, balance, mode):
    c, p = partial_case, pipeline
    controller, final = prepare(p, c, balance)
    backend, requests = connect(p, c, lose_first_response=mode == 'lost_response')
    controller._backend = backend
    if mode == 'lost_response':
        assert not backend._send_queue_item(final)
        backend, retried = connect(p, c)
        controller = restart(p, backend)
        assert controller.session is not None
        assert controller._checkout.final_payload == final.payload
        p.queue.mark_failed(final.id, error='retry after restart', retry_delay_seconds=0)
        assert backend._send_queue_item(p.queue.get_by_id(final.id))
        assert requests == retried == [final.payload]
    else:
        assert backend._send_queue_item(final)
        if mode == 'cached_payment_required':
            old = {**backend.session_final_ack(p.session_id), 'ack_state': 'PAYMENT_REQUIRED'}
            p.queue.mark_sent(final.id, status_code=200, response_json=old)
            backend, _ = connect(p, c)
            # Keep its background poll within the normal one-second interval,
            # then explicitly exercise that same recovery poll below.
            backend._settlement_last_poll[p.session_id] = time.monotonic()
            controller = restart(p, backend)
            assert controller.session is not None
            backend._refresh_settlement(p.session_id, final.id)
    ack = backend.session_final_ack(p.session_id)
    assert ack['ack_state'] == 'COMPLETED' and ack['settlement_state'] == 'SETTLED_WITH_DEBT'
    assert ack['charged'] == balance and ack['debt_remaining'] == 60000 - balance
    release_safely(controller)
    assert p.queue.get_by_id(final.id).payload == final.payload
    assert backend._send_queue_item(p.queue.get_by_id(final.id)) is False  # already sent
    assert backend.session_final_ack(p.session_id) == ack
    db = c['db_session']; db.expire_all()
    assert len(list(db.scalars(select(Order)))) == len(list(db.scalars(select(Debt)))) == 1
    assert len(list(db.scalars(select(WalletTransaction)))) == bool(balance)
    assert db.scalar(select(Debt)).remaining_amount == 60000 - balance


def test_review_ack_keeps_pi_gate_closed_even_with_safe_hardware(partial_case, pipeline):
    c, p = partial_case, pipeline
    controller, final = prepare(p, c, 50000, review=True)
    backend, _ = connect(p, c)
    controller._backend = backend
    assert backend._send_queue_item(final)
    assert backend.session_final_ack(p.session_id)['ack_state'] == 'REVIEW_REQUIRED'
    controller._hardware.door_state = 'closed'
    controller._hardware.lock_state = 'locked'
    controller._maybe_finalize_session()
    assert controller.session is not None
    db = c['db_session']; db.expire_all()
    for model in (Order, Debt, WalletTransaction):
        assert not list(db.scalars(select(model)))
