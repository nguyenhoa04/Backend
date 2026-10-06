from dataclasses import replace
import importlib.util
from pathlib import Path

import httpx
import pytest

from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from event_ledger import EventLedger
from models import FusionStatus
from edge.pi_gateway.tests.test_interaction_bundles import Harness, MILO, PEPSI


def setup(tmp_path, shared=True):
    h = Harness(tmp_path)
    settings = replace(load_settings(str(tmp_path / 'absent.env')), cabinet_id='cabinet-1', background_sync_enabled=True)
    queue = DurableQueue(h.ledger.db_path if shared else tmp_path / 'queue.db')
    backend = BackendClient(settings, queue=queue, client=httpx.Client(base_url='http://test', transport=httpx.MockTransport(lambda req: httpx.Response(200))))
    return h, queue, backend


def test_transaction_commits_bundle_and_outbox_before_wake_restart(tmp_path):
    h, queue, backend = setup(tmp_path)
    observed = []
    h.processor._atomic_outbox_writer = backend.persist_product_outbox
    h.processor._wake_outbox = lambda: observed.append((h.ledger.count(), queue.count_all()))
    h.submit(-525)
    results = h.commit(h.complete({MILO: 3, PEPSI: 1}))
    assert observed == [(2, 2)]
    assert {item.event_id for item in queue.list_all()} == {result.event_id for result in results}
    restarted = EventLedger(h.ledger.db_path)
    assert all(entry.sync_status == 'queued' for entry in restarted.list_session('session-1'))
    assert h.processor.start_session('session-1').total_quantity == 2
    assert backend.sync_pending_queue() == 2
    for result in results:
        backend.send_product_event(session_id='session-1', result=result)
    assert queue.count_all() == 2


def test_failure_between_bundle_children_rolls_back_ledger_and_outbox(tmp_path):
    h, queue, backend = setup(tmp_path)
    calls = 0
    def fail(connection, session, result):
        nonlocal calls
        backend.persist_product_outbox(connection, session, result)
        calls += 1
        if calls == 2:
            raise RuntimeError('power-loss-before-commit')
    h.processor._atomic_outbox_writer = fail
    h.submit(-525)
    candidates = h.complete({MILO: 3, PEPSI: 1})
    with pytest.raises(RuntimeError, match='power-loss'):
        h.commit(candidates)
    assert h.ledger.count() == queue.count_all() == h.processor.cart.total_quantity == 0
    # Persisted pending images still own recovery; neither source was lost.
    h.processor.start_session('session-1')
    h.processor._atomic_outbox_writer = backend.persist_product_outbox
    h.vision.start_session('session-1')
    recovered = h.vision.poll_interactions()
    assert len(h.commit(recovered)) == 2
    assert queue.count_all() == 2


def test_two_file_crash_after_enqueue_before_mark_recovers_same_id(tmp_path):
    h, queue, backend = setup(tmp_path, shared=False)
    h.submit(-190)
    result, = h.commit(h.complete({MILO: 3, PEPSI: 2}))
    assert backend.send_product_event(session_id='session-1', result=result)
    assert h.ledger.list_session('session-1')[0].sync_status == 'pending'
    h.processor._on_confirmed = lambda session, event: backend.send_product_event(session_id=session, result=event)
    h.processor.recover_pending_delivery()
    assert queue.count_all() == 1
    assert queue.list_all()[0].event_id == result.event_id
    assert h.ledger.list_session('session-1')[0].sync_status == 'queued'


def test_offline_merge_preserves_originals_queue_and_pending_vision(tmp_path):
    h, queue, backend = setup(tmp_path, shared=False)
    h.submit(-190)
    h.commit(h.complete({MILO: 3, PEPSI: 2}))
    result = h.ledger.list_session('session-1')[0].result
    backend.send_product_event(session_id='session-1', result=result)
    original_ledger, original_queue = h.ledger.db_path.read_bytes(), queue.db_path.read_bytes()
    spec = importlib.util.spec_from_file_location('merge_store', Path(__file__).parents[1] / 'scripts/merge_durable_store.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    destination = tmp_path / 'shared.db'
    module.merge(h.ledger.db_path, queue.db_path, destination)
    assert h.ledger.db_path.read_bytes() == original_ledger
    assert queue.db_path.read_bytes() == original_queue
    assert EventLedger(destination).list_session('session-1')[0].result == result
    assert DurableQueue(destination).list_all()[0].event_id == result.event_id
    assert EventLedger(destination).load_vision_state('session-1') is not None
    with pytest.raises(ValueError, match='new file'):
        module.merge(h.ledger.db_path, queue.db_path, destination)


def test_faster_polling_does_not_rewrite_unchanged_pending_state_and_recovery_keeps_image(tmp_path):
    from unittest.mock import patch
    h = Harness(tmp_path)
    h.submit(-190)
    with patch.object(h.ledger, 'save_vision_state', wraps=h.ledger.save_vision_state) as save:
        for _ in range(20):
            assert h.vision.poll_interactions() == []
        assert save.call_count == 0
        candidates = h.complete({MILO: 3, PEPSI: 2})
        assert len(candidates) == 1 and save.call_count == 1
    assert h.processor.cart.is_empty()
    stored = EventLedger(h.ledger.db_path).load_vision_state('session-1')
    assert stored.pending_interactions[0]['inventory']['counts'][MILO] == 3
    assert h.vision.start_session('session-1')
    recovered = h.vision.poll_interactions()
    assert len(h.commit(recovered)) == 1
    assert h.processor.cart.quantity_of(MILO) == 1
