"""Hardware regression: telemetry projection revisions cannot enter commerce versions."""
from sqlalchemy import select
import pytest

from app.core.config import settings
from app.core.security import create_access_token
from app.models.device_event import DeviceEvent, DeviceEventType
from app.models.order import Order
from app.models.session_cart import SessionCart
from app.models.session_finalization import SessionFinalization
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.schemas.temp_cart_telemetry import TempCartTelemetryRequest
from app.services.session_cart_service import SessionCartService
from test_session_finalization import checkout_case
from edge.pi_gateway.tests.test_checkout import pipeline, result


MILO = "milo_180ml"
PEPSI = "pepsi_can_330ml"


def telemetry(c, identity="initial", items=None):
    items = items or {}
    return c["client"].post("/api/v1/device-telemetry/temp-cart", headers=c["headers"], json={
        "session_id": str(c["session"].id), "snapshot_version": identity,
        "total_quantity": sum(items.values()),
        "items": [{"sku": sku, "quantity": quantity} for sku, quantity in items.items()],
    })


def interaction(c, sequence, identity, *, group=None, items=None, sku=MILO, action="PICKUP"):
    body = {"event_id": identity, "interaction_sequence": sequence, "status": "CONFIRMED",
            "action": action, "sku_id": sku, "quantity": (items or {}).get(sku, 1),
            "source_shelf": "shelf_1" if action == "PICKUP" else None,
            "destination_shelf": "shelf_1" if action == "RETURN" else None}
    if group:
        body.update(interaction_group_id=group, evidence={"bundle_items": items,
                    "weight_event_id": f"weight-{group}"})
    return c["event"]("product_interaction", body, identity)


def version(c):
    db = c["db_session"]; db.expire_all()
    events = list(db.scalars(select(DeviceEvent).where(DeviceEvent.session_id == c["session"].id,
                        DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION)))
    return SessionCartService.authoritative_interaction_version(events)


def projection(c):
    db = c["db_session"]; db.expire_all()
    return db.scalar(select(SessionCart).where(SessionCart.session_id == c["session"].id))


def no_payment(c):
    db = c["db_session"]; db.expire_all()
    assert db.get(Wallet, c["wallet"].id).balance == 100000
    assert not list(db.scalars(select(Order))) and not list(db.scalars(select(WalletTransaction)))


def test_hardware_temp_cart_then_two_groups_final_pays_once(checkout_case, caplog):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    assert version(c) == (0, True) and projection(c).cart_version == 1
    # Match the real outbox: physical checkout ACK precedes delayed product delivery.
    c["close"]()
    assert interaction(c, 1, "A", group="group-A", items={MILO: 1}).status_code == 201
    assert version(c) == (1, True)
    assert interaction(c, 2, "B", group="group-B", items={MILO: 1}).status_code == 201
    assert version(c) == (2, True) and projection(c).cart_version == 3
    body = c["body"](["A", "B"], version=2, quantity=2)
    with caplog.at_level("INFO", logger="app.services.session_finalization_service"):
        response = c["final"](body)
    assert response.status_code == 200, response.text
    assert response.json()["ack_state"] == "COMPLETED" and response.json()["reason"] is None
    assert response.json()["payment_status"] == "paid" and response.json()["wallet_balance"] == "76000.00"
    assert "pi_authoritative=2 backend_authoritative=2 projection=3 groups_complete=True" in caplog.text
    assert c["final"](body).json() == response.json()
    db = c["db_session"]; db.expire_all()
    assert len(list(db.scalars(select(WalletTransaction)))) == 1
    assert db.scalar(select(Order)).final_amount == 24000


def test_repeated_empty_telemetry_keeps_authoritative_zero_and_empty_final_safe(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    for index in range(5):
        assert telemetry(c, f"empty-{index}").status_code == 200
        assert version(c) == (0, True)
    c["close"]()
    result = c["final"](c["body"]([], version=0, quantity=0))
    assert result.json()["ack_state"] == "COMPLETED"
    no_payment(c)


def test_changed_fallback_projections_still_have_zero_commerce_version(checkout_case):
    c = checkout_case
    for index, items in enumerate(({}, {MILO: 1}, {PEPSI: 2}, {}), start=1):
        assert telemetry(c, f"projection-{index}", items).status_code == 200
        assert version(c) == (0, True) and projection(c).cart_version == index


@pytest.mark.parametrize("items,status", [({MILO: 1}, 200), ({}, 409), ({MILO: 4}, 409)])
def test_delayed_telemetry_never_overwrites_or_advances_authoritative_cart(checkout_case, items, status):
    c = checkout_case
    assert telemetry(c).status_code == 200
    assert interaction(c, 1, "pickup").status_code == 201
    cart = projection(c); revision = cart.cart_version; snapshot = cart.snapshot_version
    assert telemetry(c, "late", items).status_code == status
    cart = projection(c)
    assert cart.source == "pi_event" and cart.cart_version == revision and cart.snapshot_version == snapshot
    assert {item.sku_snapshot: item.quantity for item in cart.items} == {MILO: 1}
    assert version(c) == (1, True)


def test_direct_fallback_service_cannot_mutate_pi_event_cart(checkout_case):
    c = checkout_case
    assert interaction(c, 1, "pickup").status_code == 201
    db = c["db_session"]
    payload = TempCartTelemetryRequest(session_id=c["session"].id, snapshot_version="direct-late", items=[], total_quantity=0)
    SessionCartService(db).upsert_from_temp_cart(payload); db.commit()
    assert projection(c).total_quantity == 1 and projection(c).cart_version == 1 and version(c) == (1, True)


def test_first_authoritative_event_replaces_nonempty_fallback_truth(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c, items={MILO: 3, PEPSI: 2}).status_code == 200
    assert interaction(c, 1, "pickup").status_code == 201
    cart = projection(c)
    assert {item.sku_snapshot: item.quantity for item in cart.items} == {MILO: 1}
    assert cart.cart_version == 2 and version(c) == (1, True)
    c["close"]()
    response = c["final"](c["body"](["pickup"], version=1))
    assert response.json()["ack_state"] == "COMPLETED" and response.json()["wallet_balance"] == "88000.00"


def test_telemetry_only_items_cannot_be_paid_as_authoritative_truth(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c, items={MILO: 1}).status_code == 200
    c["close"]()
    response = c["final"](c["body"]([], version=0))
    assert response.json()["ack_state"] == "REVIEW_REQUIRED"
    assert response.json()["reason"] == "authoritative_cart_conflict"
    no_payment(c)


def test_single_sku_group_and_duplicate_retry_increment_once(checkout_case):
    c = checkout_case
    assert telemetry(c).status_code == 200
    for _ in range(3):
        assert interaction(c, 1, "single", group="single-group", items={MILO: 1}).status_code == 201
        assert version(c) == (1, True) and projection(c).cart_version == 2


def test_multi_sku_bundle_counts_once_only_after_last_child_commits(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    items = {MILO: 1, PEPSI: 1}
    assert interaction(c, 1, "milo", group="bundle", items=items).status_code == 201
    assert version(c) == (0, False) and projection(c).cart_version == 1
    assert interaction(c, 2, "pepsi", group="bundle", items=items, sku=PEPSI).status_code == 201
    assert version(c) == (1, True) and projection(c).cart_version == 2
    for sequence, identity, sku in ((1, "milo", MILO), (2, "pepsi", PEPSI)):
        assert interaction(c, sequence, identity, group="bundle", items=items, sku=sku).status_code == 201
    assert version(c) == (1, True) and projection(c).cart_version == 2
    c["close"]()
    body = c["body"](["milo", "pepsi"], version=1)
    body["final_items"] = [{"sku": sku, "quantity": quantity} for sku, quantity in items.items()]
    response = c["final"](body)
    assert response.json()["ack_state"] == "COMPLETED" and response.json()["wallet_balance"] == "76000.00"


def test_pickup_return_each_group_advances_even_when_cart_ends_empty(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    assert interaction(c, 1, "pickup", group="pickup-group", items={MILO: 1}).status_code == 201
    assert version(c) == (1, True)
    assert interaction(c, 2, "return", group="return-group", items={MILO: 1}, action="RETURN").status_code == 201
    assert version(c) == (2, True) and projection(c).total_quantity == 0
    c["close"]()
    assert c["final"](c["body"](["pickup", "return"], version=2, quantity=0)).json()["ack_state"] == "COMPLETED"
    no_payment(c)


@pytest.mark.parametrize("conflict,expected,reason", [
    ("missing", "AWAITING_EVENTS", "missing_interaction_sequence"),
    ("extra", "REVIEW_REQUIRED", "interaction_stream_conflict"),
    ("stale", "REVIEW_REQUIRED", "cart_version_conflict"),
    ("projection", "REVIEW_REQUIRED", "cart_version_conflict"),
])
def test_real_missing_extra_or_wrong_authoritative_version_still_blocks_payment(checkout_case, conflict, expected, reason):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    assert interaction(c, 1, "A").status_code == 201
    body = c["body"](["A", "B"], version=2, quantity=2)
    if conflict != "missing":
        assert interaction(c, 2, "B").status_code == 201
    if conflict == "extra":
        assert interaction(c, 3, "C").status_code == 201
    if conflict == "stale": body["cart_version"] = 1
    if conflict == "projection": body["cart_version"] = projection(c).cart_version
    c["close"]()
    response = c["final"](body)
    assert response.status_code == (202 if expected == "AWAITING_EVENTS" else 200)
    assert response.json()["ack_state"] == expected and response.json()["reason"] == reason
    no_payment(c)
    if conflict == "missing":
        assert interaction(c, 2, "B").status_code == 201
        assert c["final"](body).json()["ack_state"] == "COMPLETED"


def test_incomplete_bundle_cannot_finalize_even_with_underreported_stream(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    items = {MILO: 1, PEPSI: 1}
    assert interaction(c, 1, "milo", group="bundle", items=items).status_code == 201
    c["close"]()
    response = c["final"](c["body"](["milo"], version=0, quantity=0))
    assert response.status_code == 202 and response.json()["reason"] == "missing_interaction_group"
    no_payment(c)


def test_bundle_missing_child_waits_then_complete_bundle_pays_once(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    items = {MILO: 1, PEPSI: 1}
    assert interaction(c, 1, "milo", group="bundle", items=items).status_code == 201
    c["close"]()
    body = c["body"](["milo", "pepsi"], version=1)
    body["final_items"] = [{"sku": sku, "quantity": count} for sku, count in items.items()]
    assert c["final"](body).json()["ack_state"] == "AWAITING_EVENTS"
    no_payment(c)
    assert interaction(c, 2, "pepsi", group="bundle", items=items, sku=PEPSI).status_code == 201
    assert c["final"](body).json()["ack_state"] == "COMPLETED"


def test_existing_review_final_remains_immutable_after_version_fix(checkout_case):
    c = checkout_case; settings.AUTO_PAY_ON_FINALIZE = True
    assert telemetry(c).status_code == 200
    assert c["product"]().status_code == 201
    c["close"]()
    body = c["body"]()  # Correct authoritative 1, projection 2: a pre-fix rejection.
    receipt = {"ack_state": "REVIEW_REQUIRED", "final_event_id": body["final_event_id"],
               "session_id": body["session_id"], "order_id": None, "payment_status": None,
               "wallet_balance": "100000.00", "reason": "cart_version_conflict"}
    # Isolated synthetic history, never the real failed hardware session.
    db = c["db_session"]
    db.add(SessionFinalization(session_id=c["session"].id, final_event_id=body["final_event_id"],
        status="REVIEW_REQUIRED", payload_json=body, response_json=receipt)); db.commit()
    for _ in range(2):
        recovered = c["final"](body).json()
        assert {key: recovered[key] for key in receipt} == receipt
        assert recovered["settlement_state"] == "REVIEW_REQUIRED"
        assert all(recovered[key] is None for key in (
            "total", "charged", "debt_original", "debt_remaining", "debt_id", "wallet_balance_after"))
    db.expire_all(); record = db.get(SessionFinalization, c["session"].id)
    assert record.status == "REVIEW_REQUIRED" and record.payload_json == body and record.response_json == receipt
    no_payment(c)


def test_websocket_projection_versions_remain_monotonic_across_fallback_takeover(checkout_case):
    c = checkout_case
    with c["client"].websocket_connect(f"/api/v1/ws/sessions/{c['session'].id}/temp-cart") as socket:
        socket.send_json({"type": "authenticate", "access_token": create_access_token(str(c["user"].id))})
        assert socket.receive_json()["type"] == "temp_cart.connected"
        assert telemetry(c).status_code == 200
        first = socket.receive_json()["data"]
        assert first["cart_version"] == 1 and first["total_quantity"] == 0
        assert interaction(c, 1, "pickup").status_code == 201
        second = socket.receive_json()["data"]
        assert second["cart_version"] == 2 and second["total_quantity"] == 1
        assert second["cart_version"] > first["cart_version"]
    with c["client"].websocket_connect(f"/api/v1/ws/sessions/{c['session'].id}/temp-cart") as socket:
        socket.send_json({"type": "authenticate", "access_token": create_access_token(str(c["user"].id))})
        assert socket.receive_json()["type"] == "temp_cart.connected"
        assert socket.receive_json()["data"] == second
    assert version(c) == (1, True)


def test_real_pi_ledger_outbox_final_version_accepts_preceding_telemetry(pipeline, checkout_case):
    """Real Pi final generation/durable ACK against Backend HTTP, without hardware."""
    from dataclasses import replace
    import httpx
    p, c = pipeline, checkout_case
    settings.AUTO_PAY_ON_FINALIZE = True
    session_id = str(c["session"].id)
    p.processor.start_session(session_id); p.checkout.begin(session_id, p.weights)
    p.backend._resolved_cabinet_id = str(c["cabinet"].id)
    p.backend._settings = replace(p.settings, device_code=c["cabinet"].device_code,
                                  device_key=c["headers"]["X-Device-Key"])
    requests = []
    def forward(request):
        response = c["client"].request(request.method, request.url.path,
            content=request.content, headers={**dict(request.headers), **c["headers"]})
        requests.append((request.url.path, response.status_code))
        return httpx.Response(response.status_code, content=response.content)
    p.backend._client.close()
    with httpx.Client(transport=httpx.MockTransport(forward), base_url="http://backend/api/v1") as http:
        p.backend._client = http
        assert p.backend.send_temp_cart_snapshot(session_id=session_id,
            payload={"session_id": session_id, "snapshot_version": "initial-empty", "items": [], "total_quantity": 0})
        assert p.backend.sync_pending_queue(lane="telemetry") == 1
        assert version(c) == (0, True)
        p.processor.commit_reconciliation([result(identity="pi-A")])
        p.processor.commit_reconciliation([result(identity="pi-B")])
        p.detector.reset({"shelf_1": 380, "shelf_2": 452})
        assert p.backend.sync_pending_queue(lane="commerce") == 2
        p.checkout.close(session_id, now=10)
        p.checkout.confirm_lock(door_closed=True)
        for index in range(5):
            for shelf, weight in {"shelf_1": 380, "shelf_2": 452}.items():
                p.checkout.observe_final_weight(shelf, 10 + (index + 1) * .11, weight, sample_sequence=index + 1)
        final = p.checkout.advance(10.56)
        assert final["final_status"] == "FAST_FINAL" and final["cart_version"] == 2
        assert final["interaction_event_ids"] == ["pi-A", "pi-B"]
        # checkout_started is in the telemetry lane; the final waits for its ACK.
        assert p.backend.sync_pending_queue(lane="telemetry") == 1
        assert p.backend.sync_pending_queue(lane="commerce") == 1
        receipt = p.backend.session_final_ack(session_id)
        assert receipt["ack_state"] == "COMPLETED" and receipt["wallet_balance"] == "76000.00"
        assert all(item.status == "sent" for item in p.queue.list_all())
        assert requests == [("/api/v1/device-telemetry/temp-cart", 200),
            ("/api/v1/device-events", 201), ("/api/v1/device-events", 201),
            ("/api/v1/device-events", 201), (f"/api/v1/sessions/{session_id}/session-final", 200)]


def test_concurrent_delayed_fallback_waits_for_product_commit_before_reading_cart(checkout_case, tmp_path, monkeypatch):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from app.api.deps import get_db
    from app.schemas.device_event import DeviceEventCreate
    from app.services.device_event_service import DeviceEventService
    from main import app
    c = checkout_case
    assert telemetry(c).status_code == 200
    db = c["db_session"]; db.commit()
    path = tmp_path / "concurrent-cart.db"
    with sqlite3.connect(path) as destination:
        db.connection().connection.driver_connection.backup(destination)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 10})
    product_ready, allow_commit, fallback_writing = Event(), Event(), Event()
    original_commit = Session.commit
    def hold_product_commit(transaction):
        if transaction.info.get("product_writer"):
            product_ready.set()
            assert allow_commit.wait(5), "product transaction was not released"
        return original_commit(transaction)
    monkeypatch.setattr(Session, "commit", hold_product_commit)
    @event.listens_for(engine, "before_cursor_execute")
    def signal_fallback_write(connection, cursor, statement, parameters, context, many):
        if connection.info.get("fallback_writer") and (
                statement.startswith("UPDATE shopping_sessions") or statement.startswith("INSERT INTO session_cart_snapshots")):
            fallback_writing.set()
    def file_db():
        with Session(engine) as transaction:
            transaction.connection().info["fallback_writer"] = True
            yield transaction
    original_override = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = file_db
    body = DeviceEventCreate(cabinet_id=c["cabinet"].id, session_id=c["session"].id,
        device_type="raspberry_pi", device_code=c["cabinet"].device_code,
        event_type=DeviceEventType.PRODUCT_INTERACTION, correlation_id="concurrent-pickup",
        payload_json={"event_id": "concurrent-pickup", "interaction_sequence": 1,
                      "status": "CONFIRMED", "action": "PICKUP", "sku_id": MILO, "quantity": 1})
    def write_product():
        with Session(engine) as transaction:
            transaction.connection().info["fallback_writer"] = False
            transaction.info["product_writer"] = True
            DeviceEventService(transaction).create_device_event(body)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            product = pool.submit(write_product)
            try:
                assert product_ready.wait(5)
                fallback = pool.submit(telemetry, c, "concurrent-late", {PEPSI: 2})
                assert fallback_writing.wait(5)
            finally:
                allow_commit.set()
            product.result(timeout=5)
            assert fallback.result(timeout=5).status_code == 409
        with Session(engine) as transaction:
            cart = transaction.scalar(select(SessionCart))
            assert cart.source == "pi_event" and cart.cart_version == 2
            assert {item.sku_snapshot: item.quantity for item in cart.items} == {MILO: 1}
    finally:
        app.dependency_overrides[get_db] = original_override
        engine.dispose()
