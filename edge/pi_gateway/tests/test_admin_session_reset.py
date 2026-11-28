import json
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest

from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from event_ledger import EventLedger
from models import SessionContext
from session_delivery_gate import SessionDeliveryGate
from session_reset_store import SessionResetStore, SessionResetBlocked
from uart_parser import parse_uart_line
from edge.pi_gateway.tests.test_checkout import pipeline, make_controller, result


def contents(path, session_id):
    with sqlite3.connect(path) as connection:
        connection.row_factory = sqlite3.Row
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {table: [dict(row) for row in connection.execute(f'SELECT * FROM {table} WHERE session_id=?', (session_id,))]
            for table in ['outbox_queue','fusion_event_ledger','edge_session_final','edge_checkout_state','session_vision_state'] if table in tables}


def seed(queue, ledger, session_id, *, prefix):
    for shelf in ['shelf_1', 'shelf_2']:
        event = replace(result(identity=f'{prefix}-{shelf}'), source_shelf=shelf)
        ledger.append_many(session_id, [event])
        queue.enqueue(item_type='device_event:product_interaction', endpoint='/device-events',
            session_id=session_id, event_id=event.event_id, payload={'session_id': session_id}, idempotency_key=event.event_id)
    ledger.save_checkout_state(session_id, {'physical_boundary': 123})
    ledger.save_vision_state(session_id, status='door_closed', baseline={'shelf_1':{},'shelf_2':{}}, current={})
    with ledger._connect() as connection:
        connection.execute('INSERT INTO edge_session_final VALUES (?,?,?,?)',
            (session_id, f'{prefix}:final', json.dumps({'session_id': session_id,'final_status':'REVIEW_REQUIRED'}), '2026-10-29'))
        connection.execute('INSERT INTO delivery_commit_receipts VALUES (?,?,?)', (f'{prefix}:final',1,1))


@pytest.mark.parametrize('shared', [True, False])
def test_cleanup_scopes_all_tables_receipts_archives_and_permanent_fences(tmp_path, shared):
    queue_path = tmp_path/'queue.db'; ledger_path = queue_path if shared else tmp_path/'ledger.db'
    queue, ledger = DurableQueue(queue_path), EventLedger(ledger_path)
    old, other, operation = str(uuid4()), str(uuid4()), str(uuid4())
    seed(queue, ledger, old, prefix='old'); seed(queue, ledger, other, prefix='other')
    paths = tuple(dict.fromkeys((queue_path, ledger_path)))
    before = [contents(path, other) for path in paths]
    old_items = [item for item in queue.list_all() if item.session_id == old]
    store = SessionResetStore(queue_path, ledger_path)
    receipt = store.cleanup(operation, old)
    assert receipt['complete'] and len(receipt['stores']) == len(paths)
    for path, unrelated in zip(paths, before):
        assert all(not rows for rows in contents(path, old).values())
        assert contents(path, other) == unrelated
    with ledger._connect() as connection:
        assert not connection.execute("SELECT 1 FROM delivery_commit_receipts WHERE event_id LIKE 'old%'").fetchall()
        assert len(connection.execute("SELECT 1 FROM delivery_commit_receipts WHERE event_id LIKE 'other%'").fetchall()) == 3
        archive = json.loads(connection.execute('SELECT archive_json FROM session_reset_receipts WHERE session_id=?', (old,)).fetchone()[0])
        assert len(archive['fusion_event_ledger']) == 2
    assert store.cleanup(operation, old) == receipt
    assert SessionResetStore(queue_path, ledger_path).is_blocked(old)
    queue, ledger = DurableQueue(queue_path), EventLedger(ledger_path)
    with pytest.raises(SessionResetBlocked): queue.enqueue(item_type='telemetry:temp_cart', endpoint='/x', payload={'session_id': old})
    with pytest.raises(SessionResetBlocked): ledger.append_many(old, [result(identity='late')])
    with pytest.raises(SessionResetBlocked): ledger.save_checkout_state(old, {})
    with pytest.raises(SessionResetBlocked): ledger.save_vision_state(old, status='active', baseline={}, current={})
    with pytest.raises(SessionResetBlocked): ledger.commit_session_final(old, {}, outbox_writer=lambda *a: None)
    calls = []
    settings = replace(load_settings(str(tmp_path/'absent.env')), cabinet_id='cabinet', background_sync_enabled=True)
    backend = BackendClient(settings, queue=queue, client=httpx.Client(base_url='http://test',
        transport=httpx.MockTransport(lambda req: calls.append(req) or httpx.Response(200))))
    assert not backend._send_queue_item(old_items[0])
    assert not backend.send_device_event(event_type='door_closed', session_id=old, payload_json={})
    assert calls == []
    fresh = str(uuid4()); ledger.append_many(fresh, [result(identity='new')])
    assert not store.is_blocked(fresh) and len(ledger.list_session(fresh)) == 1


def test_separate_database_crash_between_commits_is_resumable_and_not_acked(tmp_path):
    queue = DurableQueue(tmp_path/'queue.db'); ledger = EventLedger(tmp_path/'ledger.db')
    old, operation = str(uuid4()), str(uuid4())
    seed(queue, ledger, old, prefix='old')
    store = SessionResetStore(queue.db_path, ledger.db_path)
    with ledger._connect() as connection:
        connection.execute("CREATE TRIGGER fail_reset BEFORE DELETE ON fusion_event_ledger BEGIN SELECT RAISE(ABORT,'TEST FAILURE'); END")
    with pytest.raises(sqlite3.IntegrityError): store.cleanup(operation, old)
    assert queue.session_reset_blocked(old) and ledger.session_reset_blocked(old)
    assert all(not rows for rows in contents(queue.db_path, old).values())
    assert ledger.list_session(old)  # Other DB transaction rolled back.
    with pytest.raises(SessionResetBlocked): queue.enqueue(item_type='x', endpoint='/x', payload={}, session_id=old)
    with ledger._connect() as connection: connection.execute('DROP TRIGGER fail_reset')
    receipt = SessionResetStore(queue.db_path, ledger.db_path).cleanup(operation, old)
    assert receipt['complete'] and len(receipt['stores']) == 2
    assert not ledger.list_session(old)
    with ledger._connect() as connection:
        assert not connection.execute("SELECT * FROM delivery_commit_receipts WHERE event_id LIKE 'old%'").fetchall()


def test_delivery_lanes_stay_concurrent_but_reset_waits_for_every_inflight_request():
    gate = SessionDeliveryGate()
    both_entered = threading.Barrier(3)
    release = threading.Event(); reset_done = threading.Event()
    def delivery():
        with gate.delivery():
            # Nested enqueue->send must not deadlock when a reset is waiting.
            with gate.delivery(): both_entered.wait(timeout=2)
            release.wait(timeout=2)
    threads = [threading.Thread(target=delivery) for _ in range(2)]
    for thread in threads: thread.start()
    both_entered.wait(timeout=2)
    def reset():
        with gate: reset_done.set()
    reset_thread = threading.Thread(target=reset); reset_thread.start()
    assert not reset_done.wait(.05)
    release.set()
    for thread in [*threads, reset_thread]: thread.join(timeout=2); assert not thread.is_alive()
    assert reset_done.is_set()


def command_for(p):
    return {'operation_id': str(uuid4()), 'session_id': p.session_id, 'cabinet_id': p.backend._resolved_cabinet_id,
            'type':'CANCEL_RESET_SESSION','state':'RESET_PENDING'}


def install_command(p, controller, command):
    controller._admin_reset_command = command
    controller._admin_reset_status_requested = time.monotonic() - .1
    controller._admin_reset_next_poll = 0
    acknowledgements = []
    controller._launch_reset_network = lambda command=None, acknowledgement=None: acknowledgements.append(acknowledgement)
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle;weight=760'))
    return acknowledgements


def test_controller_resets_two_shelves_and_requires_new_baseline_without_restart(pipeline):
    p = pipeline; controller, uart = make_controller(p)
    command = command_for(p); acks = install_command(p, controller, command)
    controller._pending_baseline_unlock = (controller.session, {})
    p.ledger.save_checkout_state(p.session_id, {'old_baseline':{'shelf_1':760,'shelf_2':452}})
    assert controller._poll_admin_reset() is True
    assert acks == []  # Must receive another real STATUS after cleanup.
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True
    assert acks[-1]['outcome'] == 'COMPLETED' and acks[-1]['cleanup_receipt']['complete']
    assert controller.session is None and controller._cart.total_quantity == 0
    assert not p.processor.has_pending_evidence and p.processor.cart.total_quantity == 0
    assert p.vision.state is None and controller._latest_shelf_weights == {}
    assert controller._last_shelf_sample_monotonic == {} and controller._pending_baseline_unlock is None
    assert 'UNLOCK' not in uart and controller.request_unlock() is False
    assert not p.ledger.load_checkout_state(p.session_id)
    assert not p.ledger.load_vision_state(p.session_id)
    assert p.backend.is_session_reset(p.session_id)
    # An offline/lost ACK must keep the local gate closed, even after cleanup.
    controller._admin_reset_result = ('ack', None)
    assert controller._poll_admin_reset() is True and controller._admin_reset_command == command
    # An acknowledgement for a different operation must never release it.
    controller._admin_reset_result = ('ack', {'state':'COMPLETED', 'operation_id':str(uuid4()), 'session_id':p.session_id})
    assert controller._poll_admin_reset() is True and controller._admin_reset_command == command
    controller._admin_reset_result = ('ack', {'state':'COMPLETED', 'operation_id':command['operation_id'], 'session_id':p.session_id})
    controller._admin_reset_next_poll = float('inf')
    assert controller._poll_admin_reset() is False
    fresh = SessionContext(session_id=str(uuid4()), session_code='NEW', cabinet_id=p.settings.cabinet_id,
        cabinet_code=p.settings.cabinet_code, qr_token=None, status='authorized')
    controller._start_session_from_pending(fresh)
    assert controller.session.session_id == fresh.session_id
    assert p.vision.state.session_id == fresh.session_id and p.vision.state.baseline == {}
    assert controller._pending_baseline_unlock is not None
    assert 'UNLOCK' not in uart  # Must collect fresh evidence from every active shelf first.


@pytest.mark.parametrize('line', [
    None, 'STATUS: door=open;lock=locked;session=idle',
    'STATUS: door=closed;lock=unlocked;session=idle',
    'STATUS: door=closed;lock=locked;session=active',
    'STATUS: door=closed;lock=locked;session=idle;relay=ON',
])
def test_reset_requires_fresh_real_safe_status_and_never_synthesizes_door_events(pipeline, line):
    p = pipeline; controller, uart = make_controller(p)
    command = command_for(p)
    acks = install_command(p, controller, command)
    controller._last_physical_status_monotonic = 0
    if line: controller._handle_uart_message(parse_uart_line(line))
    else: controller._admin_reset_status_requested = time.monotonic() - 1.1
    original_session = controller.session
    assert controller._poll_admin_reset() is True
    assert acks[-1]['outcome'] == 'RETRYABLE_FAILURE'
    assert controller.session is original_session and not p.backend.is_session_reset(p.session_id)
    assert 'UNLOCK' not in uart and not [item for item in p.queue.list_all() if item.item_type == 'device_event:door_closed']


def test_reset_refuses_different_in_memory_session_and_stale_pending_unlock(pipeline):
    p = pipeline; controller, uart = make_controller(p)
    command = {**command_for(p), 'session_id':str(uuid4())}
    acks = install_command(p, controller, command)
    original = controller.session
    controller._poll_admin_reset()
    assert acks[-1]['outcome'] == 'RETRYABLE_FAILURE' and controller.session is original
    store = SessionResetStore(p.queue.db_path, p.ledger.db_path)
    store.cleanup(command['operation_id'], command['session_id'])
    controller._admin_reset_command = None; controller._sessions.clear()
    stale = SessionContext(session_id=command['session_id'],session_code='STALE',cabinet_id='cabinet',cabinet_code='CAB',qr_token=None,status='authorized')
    controller._start_session_from_pending(stale)
    assert controller.session is None and 'UNLOCK' not in uart


def test_cleanup_waits_for_http_completion_and_no_sender_recreates_deleted_rows(tmp_path):
    queue = DurableQueue(tmp_path/'shared.db'); ledger = EventLedger(queue.db_path)
    old, operation = str(uuid4()), str(uuid4()); seed(queue, ledger, old, prefix='old')
    item = queue.list_all()[0]
    entered = threading.Event(); release = threading.Event(); cleaned = threading.Event()
    def transport(request):
        entered.set(); assert release.wait(timeout=2)
        return httpx.Response(200, json={'ack_state':'COMPLETED'})
    backend = BackendClient(replace(load_settings(str(tmp_path/'absent.env')), background_sync_enabled=True),
        queue=queue, client=httpx.Client(base_url='http://test',transport=httpx.MockTransport(transport)))
    def send(): assert backend._send_queue_item(item)
    def reset():
        with backend._session_reset_lock:
            SessionResetStore(queue.db_path, ledger.db_path).cleanup(operation, old)
        cleaned.set()
    sender = threading.Thread(target=send); sender.start(); assert entered.wait(timeout=2)
    cleaner = threading.Thread(target=reset); cleaner.start(); assert not cleaned.wait(.05)
    release.set()
    for thread in [sender,cleaner]: thread.join(timeout=3); assert not thread.is_alive()
    assert cleaned.is_set() and not queue.list_all()
    assert backend._send_queue_item(item) is False
    with ledger._connect() as connection:
        archive = json.loads(connection.execute('SELECT archive_json FROM session_reset_receipts WHERE session_id=?',(old,)).fetchone()[0])
        assert archive['outbox_queue'][0]['status'] == 'sent'


def test_physical_status_must_be_safe_again_after_cleanup_before_ack(pipeline):
    p = pipeline; controller, uart = make_controller(p)
    command = command_for(p); acks = install_command(p, controller, command)
    assert controller._poll_admin_reset() is True and acks == []
    assert p.backend.is_session_reset(p.session_id) and controller.session is None
    controller._handle_uart_message(parse_uart_line('STATUS: door=open;lock=locked;session=idle'))
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True
    assert acks[-1]['outcome'] == 'RETRYABLE_FAILURE'
    assert controller._admin_reset_command == command
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True
    assert acks[-1]['outcome'] == 'COMPLETED'
    assert 'UNLOCK' not in uart


def test_waiting_for_slow_http_never_blocks_uart_or_uses_old_safe_status(pipeline):
    p = pipeline; controller, _ = make_controller(p)
    command = command_for(p); acks = install_command(p, controller, command)
    entered = threading.Event(); release = threading.Event()
    def in_flight():
        with p.backend._session_reset_lock.delivery():
            entered.set(); release.wait(timeout=2)
    thread = threading.Thread(target=in_flight); thread.start(); assert entered.wait(timeout=2)
    try:
        started = time.monotonic()
        assert controller._poll_admin_reset() is True
        assert time.monotonic()-started < .25
        def no_http(*args, **kwargs):
            pytest.fail('UART owner must not enqueue HTTP while reset drains deliveries')
        controller._send_device_event = no_http
        controller._online_event_sent = False
        controller._last_device_seen_monotonic = time.monotonic() - controller._settings.heartbeat_interval_seconds * 3
        controller._handle_heartbeat()
        assert controller.hardware_status.is_online is False
        # The poll owner remains available for real unsafe physical transitions.
        controller._handle_uart_message(parse_uart_line('STATUS: door=open;lock=locked;session=idle'))
        assert controller.hardware_status.door_state == 'open'
    finally:
        release.set(); thread.join(timeout=2)
    controller._admin_reset_next_poll = 0
    controller._poll_admin_reset()
    assert acks[-1]['outcome'] == 'RETRYABLE_FAILURE'
    assert not p.backend.is_session_reset(p.session_id) and controller.session is not None
