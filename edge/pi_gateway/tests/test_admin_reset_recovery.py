"""Regression coverage for a live session whose Backend has already fenced it."""
import logging
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest

from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge.pi_gateway.tests.test_checkout import pipeline, make_controller
from edge.pi_gateway.tests.test_admin_session_reset import command_for, contents


def test_session_reset_409_pauses_only_old_session_and_wakes_control_poll(tmp_path):
    sid, operation, other = str(uuid4()), str(uuid4()), str(uuid4())
    calls = []
    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(409, json={'error': {'code': 'SESSION_RESET', 'details': {
            'operation_id': operation, 'reset_state': 'RESET_PENDING'}}})
    backend = BackendClient(replace(load_settings(str(tmp_path/'absent.env')), background_sync_enabled=True, cabinet_id=str(uuid4())),
        queue=DurableQueue(tmp_path/'queue.db'), client=httpx.Client(base_url='http://test/api/v1',
        transport=httpx.MockTransport(respond)))
    backend.send_device_event(event_type='door_closed', session_id=sid)
    assert backend.sync_pending_queue() == 0
    assert backend.reset_requested(sid) and not backend.reset_requested(other)
    before = len(backend._queue.list_all())
    assert not backend.send_temp_cart_snapshot(session_id=sid, payload={'session_id':sid})
    assert len(backend._queue.list_all()) == before
    assert backend._reset_control_wake.is_set()
    assert backend._queue.list_all()[0].status == 'dead_letter'  # Evidence retained until safe cleanup.
    assert backend.send_device_event(event_type='device_online', session_id=other)
    backend.sync_pending_queue()
    assert len(calls) == 2  # No further network calls for the old session.


@pytest.mark.parametrize('code', ['CONFLICT', 'RESET_HARDWARE_UNSAFE', 'IDEMPOTENCY_CONFLICT'])
def test_arbitrary_409_is_not_a_reset_signal(tmp_path, code):
    sid = str(uuid4())
    backend = BackendClient(replace(load_settings(str(tmp_path/'absent.env')), background_sync_enabled=True, cabinet_id=str(uuid4())),
        queue=DurableQueue(tmp_path/'queue.db'), client=httpx.Client(base_url='http://test',
        transport=httpx.MockTransport(lambda _: httpx.Response(409,json={'error':{'code':code}}))))
    assert backend.send_device_event(event_type='door_closed', session_id=sid)
    backend.sync_pending_queue()
    assert not backend.reset_requested(sid)
    assert backend._queue.list_all()[0].status == 'dead_letter'


def test_received_command_is_consumed_before_any_old_uart_work(pipeline):
    p = pipeline; controller, commands = make_controller(p)
    command = command_for(p)
    controller._admin_reset_result = ('commands', [command])
    controller._admin_reset_next_poll = 0
    lines = iter(['SHELF_1: TOTAL=570', 'SHELF_2: TOTAL=339', None])
    controller._bridge.read_available_line = lambda: next(lines, None)
    controller._launch_reset_network = lambda *a, **kw: None
    def old_weight(*args, **kwargs):
        pytest.fail('Old-session UART work must stop before reset processing')
    controller._handle_weight = old_weight
    controller.poll_once()
    assert controller._admin_reset_command == command
    assert 'STATUS' in commands and 'UNLOCK' not in commands
    assert not p.backend.send_device_event(event_type='door_closed', session_id=p.session_id)
    assert controller.session is not None  # No physical proof: no cleanup yet.


def test_reset_hint_pauses_uart_and_unlock_until_verified_command_arrives(pipeline):
    p = pipeline; controller, commands = make_controller(p)
    operation = str(uuid4())
    p.backend.observe_session_reset(p.session_id, operation)
    controller._bridge.read_available_line = lambda: None
    controller._admin_reset_next_poll = float('inf')
    launches = []
    controller._launch_reset_network = lambda *a, **kw: launches.append((a,kw))
    controller.poll_once()
    assert launches and controller._admin_reset_command is None
    assert controller.request_unlock() is False
    assert controller.session is not None and contents(p.queue.db_path, p.session_id)
    assert 'UNLOCK' not in commands


def test_reset_poll_uses_reserved_control_http_client_and_logs_missing_api(tmp_path, caplog):
    backend = BackendClient(replace(load_settings(str(tmp_path/'absent.env'))), queue=DurableQueue(tmp_path/'queue.db'))
    def data_lane(_):
        pytest.fail('Reset must not share the saturated outbox HTTP pool')
    backend._client.close(); backend._control_client.close()
    backend._client = httpx.Client(base_url='http://test/api/v1', transport=httpx.MockTransport(data_lane))
    backend._control_client = httpx.Client(base_url='http://test/api/v1', transport=httpx.MockTransport(
        lambda _: httpx.Response(404, json={'detail':'Not Found'})))
    try:
        with caplog.at_level(logging.WARNING):
            assert backend.get_reset_commands() == []
        assert 'ADMIN_RESET_POLL_UNAVAILABLE' in caplog.text
    finally:
        backend.close()


def test_reset_with_dead_letter_child_does_not_wait_for_checkout_delivery(pipeline):
    from edge.pi_gateway.tests.test_admin_session_reset import seed
    p = pipeline; controller, _ = make_controller(p)
    command = command_for(p)
    seed(p.queue, p.ledger, p.session_id, prefix='dead-letter')
    child = p.queue.list_all()[0]
    p.queue.quarantine(child.id, status_code=409, error='SESSION_RESET', response_json={})
    calls = []
    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={'commands':[command]})
    p.backend._client = httpx.Client(base_url='http://test/api/v1', transport=httpx.MockTransport(respond))
    controller._launch_reset_network = controller._admin_reset_network
    controller._bridge.read_available_line = lambda: None
    controller.poll_once()
    controller.poll_once()
    assert controller._admin_reset_command == command
    assert '/api/v1/device/reset-commands' in calls
    assert p.queue.get_by_id(child.id).status == 'dead_letter'  # No premature deletion without STATUS.


def test_after_reset_both_shelves_need_new_weight_and_inventory_baselines(tmp_path, monkeypatch):
    from edge.pi_gateway.tests.test_demo_baseline_startup import build_controller, fresh_snapshot_polls
    from edge.pi_gateway.tests.test_admin_session_reset import install_command
    from models import SessionContext
    from uart_parser import parse_uart_line
    h = build_controller(tmp_path, monkeypatch, active_shelves=('shelf_1','shelf_2'))
    sid, op = str(uuid4()), str(uuid4())
    settings = replace(h.settings, queue_db_path=str(h.ledger.db_path), event_ledger_db_path=str(h.ledger.db_path))
    backend = BackendClient(settings, queue=DurableQueue(h.ledger.db_path),
        client=httpx.Client(base_url='http://test',transport=httpx.MockTransport(lambda _: httpx.Response(200,json={}))))
    h.controller._backend = backend
    old = SessionContext(sid, 'OLD', 'cabinet-1', 'CAB', None, 'shopping')
    h.controller._sessions.start(old); h.processor.start_session(sid)
    h.vision.start_session(sid)
    h.controller._latest_shelf_weights.update({'shelf_1':999,'shelf_2':999})
    command = {'operation_id':op,'session_id':sid,'cabinet_id':'cabinet-1','type':'CANCEL_RESET_SESSION'}
    acks = install_command(h, h.controller, command)
    h.controller._poll_admin_reset()
    h.controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    h.controller._admin_reset_next_poll = 0
    h.controller._poll_admin_reset()
    assert acks[-1]['outcome'] == 'COMPLETED'
    h.controller._admin_reset_result = ('ack', {**command,'state':'COMPLETED'})
    h.controller._admin_reset_next_poll = float('inf')
    h.controller._poll_admin_reset()
    fresh = SessionContext(str(uuid4()), 'NEW', 'cabinet-1', 'CAB', None, 'authorized')
    h.controller._start_session_from_pending(fresh)
    assert h.vision.state.baseline == {} and h.controller._latest_shelf_weights == {}
    h.auto_snapshots[0] = True
    second = h.snapshot_weights.pop('shelf_2')
    fresh_snapshot_polls(h, 6)
    assert h.detector.is_stable('shelf_1') and not h.detector.is_stable('shelf_2')
    assert h.jobs == [] and 'UNLOCK' not in h.commands
    h.snapshot_weights['shelf_2'] = second
    fresh_snapshot_polls(h, 6)
    assert h.vision.state.baseline_valid
    assert {shelf for shelf, purpose, _ in h.jobs if purpose == 'baseline'} == {'shelf_1','shelf_2'}
    assert h.commands.count('UNLOCK') == 1
    assert h.controller.session.session_id == fresh.session_id
    assert h.processor.cart.total_quantity == 0


def test_safe_status_drives_reset_immediately_without_two_second_poll_delay(pipeline, monkeypatch):
    from uart_parser import parse_uart_line
    p = pipeline; controller, commands = make_controller(p)
    clock = [100.0]
    monkeypatch.setattr('admin_session_reset.time.monotonic', lambda: clock[0])
    command = command_for(p)
    controller._admin_reset_result = ('commands',[command])
    controller._admin_reset_next_poll = 102
    acks=[]
    controller._launch_reset_network = lambda command=None, acknowledgement=None: acks.append(acknowledgement)
    assert controller._poll_admin_reset() is True
    assert acks == [] and controller._admin_reset_command == command
    clock[0] += .05
    assert controller._poll_admin_reset() is True and not acks  # Await the real UART response.
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    controller._poll_admin_reset()
    assert controller.session is None and acks == []
    clock[0] += .05
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    controller._poll_admin_reset()
    assert acks[-1]['outcome'] == 'COMPLETED'
    assert clock[0] < 100.2 and 'UNLOCK' not in commands
