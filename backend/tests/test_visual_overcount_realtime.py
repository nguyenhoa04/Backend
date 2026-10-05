from dataclasses import replace
import json

import httpx

from app.core.security import create_access_token
from app.models.session_cart import SessionCart
from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI
from models import FusionStatus
from shelf_config import load_default_shelf_configuration
from test_loadcell_flow import seed_demo_inventory
from test_session_cart_realtime import _create_session


def test_partial_pepsi_occlusion_bundle_updates_backend_websocket_before_close_and_replays_safely(
    client, db_session, cabinet_factory, user_factory, device_headers_for_cabinet, tmp_path,
):
    cabinet = cabinet_factory()
    seed_demo_inventory(db_session, cabinet, quantity=2)
    session = _create_session(db_session, cabinet, user_factory())
    headers = device_headers_for_cabinet(cabinet)
    settings = replace(load_settings(str(tmp_path / "absent.env")), cabinet_id=str(cabinet.id),
        device_code=headers["X-Device-Code"], device_key=headers["X-Device-Key"], background_sync_enabled=True)
    requests = []
    def handler(request):
        requests.append(request)
        response = client.request(request.method, request.url.raw_path.decode(),
            json=json.loads(request.content), headers=dict(request.headers))
        return httpx.Response(response.status_code, json=response.json())
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration())
    queue_path = tmp_path / "queue.db"
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(queue_path))
        shop.processor._on_confirmed = lambda _, result: backend.send_product_event(session_id=str(session.id), result=result)
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(session.user_id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            weight = shop.submit("shelf_1", -513)
            candidate, = shop.complete({MILO: 1, PEPSI: 0})
            results = shop.commit([candidate])
            assert len(results) == 2 and all(result.status == FusionStatus.CONFIRMED for result in results)
            assert shop.processor.cart.total_quantity == 2 and len(shop.jobs) == 1
            assert shop.vision.state.status == "door_open"
            # No HTTP delivery yet: a restart/network outage cannot lose the
            # confirmed bundle, and replay of its Pi ledger cannot duplicate it.
            backend = BackendClient(settings, client=http, queue=DurableQueue(queue_path))
            shop.processor.start_session("shop")
            assert backend.sync_pending_queue(limit=1) == 1
            db_session.expire_all()
            cart = db_session.query(SessionCart).filter_by(session_id=session.id).one_or_none()
            assert cart is None or cart.total_quantity == 0  # No partial bundle cart.
            # A second restart after one child was acknowledged resumes the
            # durable remaining child, not another copy of the first movement.
            backend = BackendClient(settings, client=http, queue=DurableQueue(queue_path))
            assert backend.sync_pending_queue() == 1
            # Existing backend semantics commit the whole bundle atomically
            # and publish ONE snapshot, never the intermediate Milo-only cart.
            event = websocket.receive_json()
            assert event["type"] == "temp_cart.updated"
            assert {item["sku"]: item["quantity"] for item in event["data"]["items"]} == {MILO: 1, PEPSI: 1}
            assert event["data"]["total_quantity"] == 2
            assert event["data"]["subtotal"] == 24000
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 2
            assert shop.processor.handle_weight(weight) == shop.processor.handle_vision(candidate) == []
            assert backend.sync_pending_queue() == 0
            # Replaying identical HTTP events is also idempotent at FastAPI.
            for request in list(requests):
                replay = client.request(request.method, request.url.raw_path.decode(),
                    json=json.loads(request.content), headers=dict(request.headers))
                assert replay.status_code < 300
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 2
