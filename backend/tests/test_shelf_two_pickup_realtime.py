from dataclasses import replace
import json

import httpx
import pytest

from app.core.security import create_access_token
from app.models.session_cart import SessionCart
from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, NABATI, POCKY, TH
from shelf_config import load_default_shelf_configuration
from models import FusionStatus
from test_loadcell_flow import seed_demo_inventory
from test_session_cart_realtime import _create_session


@pytest.mark.parametrize("layout", ["previous_th_layout", "snacks_only"])
def test_occluded_shelf_two_nabati_pickup_then_putback_updates_backend_websocket_before_close(
    client, db_session, cabinet_factory, user_factory, device_headers_for_cabinet, tmp_path, monkeypatch, layout,
):
    cabinet = cabinet_factory()
    seed_demo_inventory(db_session, cabinet, quantity=2)
    user = user_factory()
    session = _create_session(db_session, cabinet, user)
    headers = device_headers_for_cabinet(cabinet)
    settings = replace(load_settings(str(tmp_path / "absent.env")), cabinet_id=str(cabinet.id),
        device_code=headers["X-Device-Code"], device_key=headers["X-Device-Key"], background_sync_enabled=True)
    def handler(request):
        response = client.request(request.method, request.url.raw_path.decode(),
            json=json.loads(request.content), headers=dict(request.headers))
        return httpx.Response(response.status_code, json=response.json())
    clock = [100.0]
    monkeypatch.setattr("shelf_vision.time.monotonic", lambda: clock[0])
    shop = Shop(tmp_path / "ledger.db", shelves=load_default_shelf_configuration() if layout == "snacks_only" else None)
    shop.vision._retry_delay_seconds = .5
    stock = shop.stock["shelf_2"]
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        shop.processor._on_confirmed = lambda _, result: backend.send_product_event(session_id=str(session.id), result=result)
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            weight = shop.submit("shelf_2", -45.5)
            hidden_sku = TH if layout == "previous_th_layout" else POCKY
            assert shop.complete({**stock, NABATI: 0, hidden_sku: 0}) == []
            assert backend.sync_pending_queue() == 0  # Never publish occluded/raw evidence.
            assert shop.processor.cart.total_quantity == 0
            clock[0] += .51
            assert shop.vision.poll_interactions() == []
            candidate, = shop.complete({**stock, NABATI: 0})
            result, = shop.commit([candidate])
            assert result.status == FusionStatus.CONFIRMED
            assert backend.sync_pending_queue() == 1
            picked = websocket.receive_json()
            assert picked["type"] == "temp_cart.updated"
            assert {item["sku"]: item["quantity"] for item in picked["data"]["items"]} == {NABATI: 1}
            shop.submit("shelf_2", 45.5)
            returned, = shop.commit(shop.complete(stock))
            assert returned.status == FusionStatus.CONFIRMED
            assert backend.sync_pending_queue() == 1
            putback = websocket.receive_json()
            assert putback["type"] == "temp_cart.updated"
            assert putback["data"]["items"] == []
            assert putback["data"]["total_quantity"] == 0
            assert shop.processor.handle_weight(weight) == []
            assert shop.processor.handle_vision(candidate) == []
            assert backend.sync_pending_queue() == 0
            assert shop.vision.state.status == "door_open"
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 0
