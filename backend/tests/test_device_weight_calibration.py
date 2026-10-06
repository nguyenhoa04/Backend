from dataclasses import replace
import json

import httpx

from app.core.security import create_access_token
from app.models.cabinet_inventory import CabinetInventory
from app.models.session_cart import SessionCart
from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, NABATI, TH
from models import FusionStatus
from test_loadcell_flow import seed_demo_inventory
from test_session_cart_realtime import _create_session


def set_measured_calibration(product, mean, tolerance):
    product.weight_mean_grams = mean
    product.weight_tolerance_grams = tolerance
    product.weight_std_dev_grams = 1
    product.weight_min_grams = mean - 2
    product.weight_max_grams = mean + 2
    product.weight_sample_count = 20


def test_device_inventory_opt_in_exposes_current_product_calibration_only_for_own_cabinet(
    client, db_session, cabinet_factory, device_headers_for_cabinet,
):
    cabinet = cabinet_factory()
    other = cabinet_factory()
    seed_demo_inventory(db_session, cabinet, quantity=1)
    inventory = db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id, sku=NABATI).one()
    set_measured_calibration(inventory.product, 64, 7)
    db_session.commit()
    endpoint = f"/api/v1/device/inventory?sku={NABATI}"
    headers = device_headers_for_cabinet(cabinet)
    assert client.get(endpoint, headers=headers).json()["items"] == [{"sku": NABATI, "quantity": 1}]
    response = client.get(endpoint + "&include_weight_calibration=true", headers=headers)
    assert response.status_code == 200
    item, = response.json()["items"]
    assert item["quantity"] == 1 and item["sku"] == NABATI
    assert item["weight_calibration"] == {
        "unit_weight_grams": inventory.product.unit_weight_grams,
        "weight_tolerance_grams": 7, "weight_mean_grams": 64,
        "weight_std_dev_grams": 1, "weight_min_grams": 62,
        "weight_max_grams": 66, "weight_sample_count": 20,
    }
    assert "unit_price" not in item["weight_calibration"]
    assert client.get(endpoint + "&include_weight_calibration=true").status_code == 401
    assert client.get(endpoint + "&include_weight_calibration=true",
        headers=device_headers_for_cabinet(other)).json()["items"] == []


def test_backend_calibrated_shelf_two_returns_remove_cart_and_broadcast_immediately(
    client, db_session, cabinet_factory, user_factory, device_headers_for_cabinet, tmp_path,
):
    shop = Shop(tmp_path / "ledger.db")
    cabinet = cabinet_factory()
    seed_demo_inventory(db_session, cabinet, quantity=2)
    for inventory in db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id):
        shelf = shop.shelves.shelf_for_sku(inventory.sku)
        inventory.quantity = shop.stock[shelf][inventory.sku]
        if inventory.sku in {NABATI, TH}:
            set_measured_calibration(inventory.product, 64 if inventory.sku == NABATI else 130,
                                     7 if inventory.sku == NABATI else 10)
    db_session.commit()
    user = user_factory()
    session = _create_session(db_session, cabinet, user)
    headers = device_headers_for_cabinet(cabinet)
    settings = replace(load_settings(str(tmp_path / "absent.env")), cabinet_id=str(cabinet.id),
        device_code=headers["X-Device-Code"], device_key=headers["X-Device-Key"], background_sync_enabled=True)
    def handler(request):
        response = client.request(request.method, request.url.raw_path.decode(),
            json=json.loads(request.content) if request.content else None, headers=dict(request.headers))
        return httpx.Response(response.status_code, json=response.json())
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        stock = backend.request_shelf_inventory({shelf: shop.shelves.expected_skus(shelf)
                                               for shelf in shop.vision.active_shelves}).result(timeout=2)
        assert stock == shop.stock
        shop.vision.end_session()
        shop.processor.start_session(str(session.id))
        shop.vision.start_session(str(session.id))
        shop.vision._inventory_provider = lambda: backend.request_shelf_inventory(
            {shelf: shop.shelves.expected_skus(shelf) for shelf in shop.vision.active_shelves})
        shop.vision.request_baseline()
        for shelf, _, future in shop.jobs:
            future.set_result(shop.inventory(shelf, shop.stock[shelf]))
        # Wait for asynchronous HTTP explicitly in the test, never in gateway.
        shop.vision.poll_baseline()
        if shop.vision._baseline_inventory_future is not None:
            shop.vision._baseline_inventory_future.result(timeout=2)
            assert shop.vision.poll_baseline() is True
        assert shop.vision.state.baseline_valid
        shop.processor._on_confirmed = lambda session_id, result: backend.send_product_event(session_id=session_id, result=result)
        stock = shop.stock["shelf_2"]
        steps = [(-64, {**stock, NABATI: 0}, {NABATI: 1}),
                 (64, stock, {}), (-130, {**stock, TH: 1}, {TH: 1}), (130, stock, {})]
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            for delta, counts, expected_cart in steps:
                weight = shop.submit("shelf_2", delta)
                candidates = shop.complete(counts)
                result, = shop.commit(candidates)
                assert result.status == FusionStatus.CONFIRMED
                assert backend.sync_pending_queue() == 1
                event = websocket.receive_json()
                assert event["type"] == "temp_cart.updated"
                assert {item["sku"]: item["quantity"] for item in event["data"]["items"]} == expected_cart
                assert shop.processor.handle_weight(weight) == []
                assert shop.processor.handle_vision(candidates[0]) == []
            assert shop.processor.cart.uncertain_events == 0
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 0
