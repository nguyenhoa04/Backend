"""Real FastAPI routes + gateway stores/controller, isolated DB and mocked UART/HTTP."""
from dataclasses import replace
from uuid import UUID
import httpx

from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet_transaction import WalletTransaction
from app.models.debt import Debt
from edge.pi_gateway.tests.test_checkout import pipeline, make_controller
from test_admin_session_reset import reset_case
from uart_parser import parse_uart_line


def test_admin_to_gateway_ack_then_fresh_qr_without_process_restart(reset_case, pipeline, caplog):
    caplog.set_level('INFO')
    c, p = reset_case, pipeline
    sid = str(c['session'].id)
    # Keep the fixture's unrelated session as a sentinel in the same store.
    p.session_id = sid
    p.processor.start_session(sid)
    p.vision._state.session_id = sid
    p.vision._persist()
    p.checkout.begin(sid, {'shelf_1': 760, 'shelf_2': 452})
    p.settings = replace(p.settings, cabinet_id=str(c['cabinet'].id), cabinet_code=c['cabinet'].cabinet_code,
        device_code=c['cabinet'].device_code, device_key=c['headers']['X-Device-Key'])
    p.backend._settings = p.settings
    p.backend._resolved_cabinet_id = str(c['cabinet'].id)
    def forward(request):
        result = c['client'].request(request.method, '/api/v1' + request.url.path,
            headers={key:value for key,value in request.headers.items() if key.lower() not in {'host','content-length'}}, content=request.content)
        return httpx.Response(result.status_code, json=result.json())
    # Match BackendClient's real /api/v1 prefix exactly.
    p.backend._client = httpx.Client(base_url='http://isolated', transport=httpx.MockTransport(forward))
    controller, uart = make_controller(p)
    operation = c['start']().json()
    assert operation['state'] == 'RESET_PENDING'
    # Reproduce stale telemetry reaching the already fenced Backend. Preserve
    # its dead-letter evidence while control polling independently proceeds.
    assert p.backend.send_device_event(event_type='device_online', session_id=sid)
    assert p.backend.sync_pending_queue() == 0
    assert p.backend.reset_requested(sid)
    assert any(row.status == 'dead_letter' for row in p.queue.list_all())
    controller._launch_reset_network = controller._admin_reset_network
    controller._poll_admin_reset()  # GET command through real cabinet-bound auth.
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True
    assert 'STATUS' in uart and 'UNLOCK' not in uart
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle;weight=760'))
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True  # Cleanup is not yet a physical ACK.
    controller._handle_uart_message(parse_uart_line('STATUS: door=closed;lock=locked;session=idle'))
    controller._admin_reset_next_poll = 0
    assert controller._poll_admin_reset() is True  # Real authenticated ACK route.
    controller._admin_reset_next_poll = float('inf')
    assert controller._poll_admin_reset() is False
    c['db_session'].expire_all()
    assert c['db_session'].get(ShoppingSession, UUID(sid)).status == ShoppingSessionStatus.CANCELLED
    assert controller.session is None and p.vision.state is None
    assert p.backend.is_session_reset(sid)
    fresh = c['client'].post('/api/v1/sessions/request-unlock', headers=c['customer_headers'],
        json={'cabinet_code': c['cabinet'].cabinet_code})
    assert fresh.status_code == 201, fresh.text
    pending = p.backend.get_pending_unlock()
    assert pending.session_id == fresh.json()['session_id'] and pending.session_id != sid
    controller._start_session_from_pending(pending)
    assert controller.session.session_id == pending.session_id
    assert p.vision.state.baseline == {}  # Old multi-shelf baseline is not reused.
    assert 'UNLOCK' not in uart  # Must await fresh physical samples and inventory.
    assert not p.backend.send_device_event(event_type='door_closed', session_id=sid, payload_json={})
    assert c['db_session'].query(WalletTransaction).count() == 0 and c['db_session'].query(Debt).count() == 0
    for stage in ('COMMAND_DELIVERED', 'COMMAND_RECEIVED', 'CLEANUP_COMPLETED', 'ACK_SENT', 'ACK_ACCEPTED'):
        assert f'ADMIN_RESET_{stage} operation={operation["operation_id"]} session={sid}' in caplog.text
