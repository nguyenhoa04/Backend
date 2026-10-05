from dataclasses import replace
import json

import httpx

from app.core.security import create_access_token
from app.models.session_cart import SessionCart
from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI
from edge.pi_gateway.tests.test_interaction_vote_tiebreak import worker_for, inventory, complete_inventory
from models import FusionStatus
from shelf_config import load_default_shelf_configuration
from test_loadcell_flow import seed_demo_inventory
from test_session_cart_realtime import _create_session


def test_milo_then_pepsi_retry_tie_broadcasts_two_items_before_door_close(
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
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        shop.processor._on_confirmed = lambda _, result: backend.send_product_event(session_id=str(session.id), result=result)
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(session.user_id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            shop.submit("shelf_1", -190)
            shop.commit(shop.complete({MILO: 1, PEPSI: 2}))
            assert backend.sync_pending_queue() == 1
            assert websocket.receive_json()["data"]["total_quantity"] == 1
            weight = shop.submit("shelf_1", -328)
            assert shop.complete({MILO: 0, PEPSI: 1}) == []
            assert backend.sync_pending_queue() == 0
            assert shop.processor.cart.total_quantity == 1
            worker, _ = worker_for(shop, [
                {MILO: 0, PEPSI: 1}, {MILO: 1, PEPSI: 1}, {MILO: 1, PEPSI: 1},
            ])
            candidate, = complete_inventory(shop, inventory(worker))
            pepsi, = shop.commit([candidate])
            assert pepsi.status == FusionStatus.CONFIRMED
            assert backend.sync_pending_queue() == 1
            event = websocket.receive_json()
            assert event["type"] == "temp_cart.updated"
            assert {item["sku"]: item["quantity"] for item in event["data"]["items"]} == {MILO: 1, PEPSI: 1}
            assert event["data"]["total_quantity"] == 2
            assert shop.processor.cart.uncertain_events == 0
            assert shop.vision.state.status == "door_open"
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 2
            assert shop.processor.handle_weight(weight) == shop.processor.handle_vision(candidate) == []
            assert backend.sync_pending_queue() == 0 and len(requests) == 2
            for delta, counts, expected in [
                (190, {MILO: 2, PEPSI: 1}, {PEPSI: 1}), (326, {MILO: 2, PEPSI: 2}, {}),
            ]:
                shop.submit("shelf_1", delta)
                returned, = shop.commit(shop.complete(counts))
                assert returned.status == FusionStatus.CONFIRMED
                assert backend.sync_pending_queue() == 1
                event = websocket.receive_json()
                assert {item["sku"]: item["quantity"] for item in event["data"]["items"]} == expected
            assert shop.processor.cart.total_quantity == 0
