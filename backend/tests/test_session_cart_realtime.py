from __future__ import annotations

from uuid import uuid4
from concurrent.futures import Future
from dataclasses import replace
import json
import time
from types import SimpleNamespace

import httpx

from app.core.security import create_access_token
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.cabinet_inventory import CabinetInventory
from app.models.session_cart import SessionCart
from backend_client import BackendClient
from config import load_settings
from durable_queue import DurableQueue
from edge_event_processor import EdgeEventProcessor
from event_ledger import EventLedger
from models import FusionStatus, ShelfInventory, WeightEvent
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from shelf_config import load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from test_loadcell_flow import seed_demo_inventory


def _create_session(db_session, cabinet, user) -> ShoppingSession:
    session = ShoppingSession(
        session_code=f"WS-{uuid4().hex[:12].upper()}",
        user_id=user.id,
        cabinet_id=cabinet.id,
        status=ShoppingSessionStatus.SHOPPING,
    )
    db_session.add(session)
    db_session.commit()
    db_session.refresh(session)
    return session


def test_temp_cart_websocket_pushes_device_update(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-WS-001")
    user = user_factory(email="cart-ws@example.com")
    session = _create_session(db_session, cabinet, user)

    with client.websocket_connect(
        f"/api/v1/ws/sessions/{session.id}/temp-cart"
    ) as websocket:
        websocket.send_json(
            {
                "type": "authenticate",
                "access_token": create_access_token(str(user.id)),
            }
        )
        connected = websocket.receive_json()
        assert connected == {
            "type": "temp_cart.connected",
            "session_id": str(session.id),
        }

        response = client.post(
            "/api/v1/device-telemetry/temp-cart",
            headers=device_headers_for_cabinet(cabinet),
            json={
                "session_id": str(session.id),
                "snapshot_version": "ws-v1",
                "total_quantity": 1,
                "items": [
                    {
                        "sku": "milo",
                        "name": "Milo",
                        "quantity": 1,
                        "unit_price": 12000,
                        "unit_weight_grams": 110.0,
                    }
                ],
            },
        )
        assert response.status_code == 200, response.text

        event = websocket.receive_json()
        assert event["type"] == "temp_cart.updated"
        assert event["data"]["session_id"] == str(session.id)
        assert event["data"]["snapshot_version"] == "ws-v1"
        assert event["data"]["total_quantity"] == 1
        assert event["data"]["subtotal"] == 12000
        assert event["data"]["items"][0]["sku"] == "milo"


def test_temp_cart_websocket_rejects_a_different_customer(
    client,
    cabinet_factory,
    user_factory,
    db_session,
) -> None:
    cabinet = cabinet_factory(cabinet_code="CAB-WS-002")
    owner = user_factory(email="cart-owner@example.com")
    stranger = user_factory(email="cart-stranger@example.com")
    session = _create_session(db_session, cabinet, owner)

    with client.websocket_connect(
        f"/api/v1/ws/sessions/{session.id}/temp-cart"
    ) as websocket:
        websocket.send_json(
            {
                "type": "authenticate",
                "access_token": create_access_token(str(stranger.id)),
            }
        )
        event = websocket.receive_json()
        assert event == {
            "type": "error",
            "message": "You cannot access this shopping cart.",
        }


def test_live_confirmed_milo_movements_persist_and_broadcast_before_checkout(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session, tmp_path,
):
    cabinet = cabinet_factory(cabinet_code="CAB-WS-LIVE-MILO")
    seed_demo_inventory(db_session, cabinet, quantity=0)
    for sku, count in (("milo_180ml", 4), ("pepsi_can_330ml", 2)):
        db_session.query(CabinetInventory).filter_by(cabinet_id=cabinet.id, sku=sku).one().quantity = count
    db_session.commit()
    user = user_factory()
    session = _create_session(db_session, cabinet, user)
    headers = device_headers_for_cabinet(cabinet)
    settings = replace(
        load_settings(str(tmp_path / "absent.env")), cabinet_id=str(cabinet.id),
        device_code=headers["X-Device-Code"], device_key=headers["X-Device-Key"],
        background_sync_enabled=True,
    )
    def handler(request):
        response = client.request(
            request.method, request.url.raw_path.decode(),
            json=json.loads(request.content) if request.content else None,
            headers=dict(request.headers),
        )
        return httpx.Response(response.status_code, json=response.json())
    shelves = load_default_shelf_configuration()
    catalog = load_default_catalog(shelves)
    ledger = EventLedger(tmp_path / "ledger.db")
    milo, pepsi = "milo_180ml", "pepsi_can_330ml"
    def inventory(count, sequence):
        return ShelfInventory(
            shelf_id="shelf_1", counts={milo: count, pepsi: 2},
            confidences={milo: .952, pepsi: .91}, captured_at_monotonic=time.monotonic(),
            frame_sequences=(sequence,), valid=True,
        )
    inventories = [inventory(4, 1), inventory(3, 2), inventory(4, 3)]
    def submit(shelf_id, *, purpose, frame_count):
        assert shelf_id == "shelf_1" and frame_count == 3
        future = Future()
        future.set_result(inventories.pop(0))
        return future
    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        vision = ShelfVisionCoordinator(
            worker=SimpleNamespace(submit=submit), ledger=ledger, shelves=shelves,
            burst_frames=3, baseline_frames=3, final_frames=3, active_shelves=("shelf_1",),
            inventory_provider=lambda: backend.request_shelf_inventory({"shelf_1": (milo, pepsi)}),
        )
        processor = EdgeEventProcessor(
            fusion=SensorFusionEngine(catalog=catalog, shelves=shelves, config=SensorFusionConfig()),
            ledger=ledger, reducer=TempCartReducer(catalog),
            on_confirmed=lambda session_id, result: backend.send_product_event(session_id=session_id, result=result),
        )
        processor.start_session(str(session.id))
        vision.start_session(str(session.id))
        vision.request_baseline()
        baseline = vision.poll_baseline()
        if baseline is None:
            vision._baseline_inventory_future.result(timeout=2)
            baseline = vision.poll_baseline()
        assert baseline is True
        assert vision.state.baseline["shelf_1"].counts == {milo: 4, pepsi: 2}
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            for index, delta in enumerate((-190, 190), start=1):
                weight = WeightEvent(
                    event_id=f"milo-live-{index}", shelf_id="shelf_1", before_weight_g=1500 if delta < 0 else 1310,
                    after_weight_g=1310 if delta < 0 else 1500, delta_weight_g=delta,
                    timestamp_monotonic=time.monotonic(), sample_count=5,
                )
                assert processor.handle_weight(weight) == []
                vision.submit_weight_event(weight)
                candidate = vision.poll_interactions()[0]
                result = processor.handle_vision(candidate)[0]
                assert result.status == FusionStatus.CONFIRMED
                vision.acknowledge_interaction(candidate)
                quantity = 1 if delta < 0 else 0
                assert processor.cart.quantity_of(milo) == quantity
                snapshot = processor.cart.to_temp_cart_payload(
                    session_id=str(session.id), snapshot_version=f"milo-live-{index}",
                )
                backend.send_temp_cart_snapshot(session_id=str(session.id), payload=snapshot)
                assert backend.sync_pending_queue() == 2
                # Only confirmed product evidence broadcasts; the matching
                # fallback snapshot no longer duplicates realtime delivery.
                message = websocket.receive_json()
                assert message["type"] == "temp_cart.updated"
                assert message["cart"] == message["data"]
                assert message["data"]["total_quantity"] == quantity
                assert [item["sku"] for item in message["data"]["items"]] == ([milo] if quantity else [])
                db_session.expire_all()
                cart = db_session.query(SessionCart).filter_by(session_id=session.id).one()
                assert cart.total_quantity == quantity
                assert session.status == ShoppingSessionStatus.SHOPPING
                assert backend.send_product_event(session_id=str(session.id), result=result)
                assert backend.send_temp_cart_snapshot(session_id=str(session.id), payload=snapshot)
                assert backend.sync_pending_queue() == 0
                assert processor.handle_vision(candidate) == []
                assert processor.handle_weight(weight) == []
                assert processor.cart.total_quantity == quantity
            # Distinct HTTP retry keys still cannot reapply a business event.
            for entry in ledger.list_session(str(session.id)):
                queued = backend._queue.get_latest_by_idempotency_key(f"product-event:{entry.result.event_id}")
                response = client.post("/api/v1/device-events", json=queued.payload,
                                       headers={**headers, "Idempotency-Key": f"retry-{entry.result.event_id}"})
                assert response.status_code == 201, response.text
                assert websocket.receive_json()["data"]["total_quantity"] == 0
            db_session.expire_all()
            assert db_session.query(SessionCart).one().total_quantity == 0


def test_sequential_catchup_and_pepsi_return_broadcast_correct_cart_before_checkout(
    client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session, tmp_path,
):
    from edge.pi_gateway.tests.test_confirmed_vision_reference import Shop, MILO, PEPSI

    cabinet = cabinet_factory(cabinet_code="CAB-WS-SEQUENTIAL")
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

    with httpx.Client(base_url="http://backend.test/api/v1", transport=httpx.MockTransport(handler)) as http:
        backend = BackendClient(settings, client=http, queue=DurableQueue(tmp_path / "queue.db"))
        shop = Shop(tmp_path / "ledger.db")
        shop.processor._on_confirmed = lambda local_session, result: backend.send_product_event(
            session_id=str(session.id), result=result)
        with client.websocket_connect(f"/api/v1/ws/sessions/{session.id}/temp-cart") as websocket:
            websocket.send_json({"type": "authenticate", "access_token": create_access_token(str(user.id))})
            assert websocket.receive_json()["type"] == "temp_cart.connected"
            for delta in (-190, -335):
                shop.submit("shelf_1", delta)
                assert shop.complete({MILO: 1, PEPSI: 1}) == []
                shop.commit(shop.complete({MILO: 1, PEPSI: 1}))
            assert shop.processor.cart.uncertain_events == 0
            assert backend.sync_pending_queue() == 2  # Only two confirmed commerce corrections.
            assert websocket.receive_json()["data"]["total_quantity"] == 1
            picked = websocket.receive_json()
            assert picked["type"] == "temp_cart.updated"
            assert picked["data"]["total_quantity"] == 2
            assert {item["sku"]: item["quantity"] for item in picked["data"]["items"]} == {MILO: 1, PEPSI: 1}
            returned_weight = shop.submit("shelf_1", 335)
            candidates = shop.complete({MILO: 1, PEPSI: 2})
            returned, = shop.commit(candidates)
            assert returned.status == FusionStatus.CONFIRMED
            assert backend.sync_pending_queue() == 1
            updated = websocket.receive_json()
            assert updated["type"] == "temp_cart.updated"
            assert updated["data"]["total_quantity"] == 1
            assert {item["sku"]: item["quantity"] for item in updated["data"]["items"]} == {MILO: 1}
            db_session.expire_all()
            assert db_session.query(SessionCart).filter_by(session_id=session.id).one().total_quantity == 1
            assert session.status == ShoppingSessionStatus.SHOPPING
            assert shop.processor.handle_weight(returned_weight) == []
            assert shop.processor.handle_vision(candidates[0]) == []
            assert backend.send_product_event(session_id=str(session.id), result=returned)
            assert backend.sync_pending_queue() == 0
