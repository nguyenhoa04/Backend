"""
Integration tests cho Loadcell Weight Flow (backend).

Flow thật:
  1. User scan QR → session SHOPPING
  2. Pi nhận UART weight delta → compute detection → push temp-cart lên backend
  3. Backend lưu SessionCartSnapshot (source="pi")
  4. Door closed → cart_ready event
  5. Pi finalize cart với payload từ loadcell (source="raspberry_pi_gateway")
  6. Backend tạo Order → session PENDING_CHECKOUT

Tất cả test trong file này chỉ dùng HTTP API, không import pi_gateway code.
"""
from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest

from app.core.security import create_access_token
from app.core.demo_product_catalog import AI_CLASS_TO_SKU, DEMO_PRODUCTS
from app.models.cabinet_inventory import CabinetInventory
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product
from app.models.session_cart import SessionCart
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.models.shopping_session import ShoppingSessionStatus
from app.models.shopping_session import ShoppingSession
from app.services.temp_cart_telemetry_store import temp_cart_telemetry_store


def seed_demo_inventory(db_session, cabinet, quantity: int = 10) -> None:
    for product in DEMO_PRODUCTS:
        product_model = Product(
            sku=product["sku"],
            name=product["name"],
            ai_class=product["ai_class"],
            unit="box",
            unit_price=product["unit_price"],
            unit_weight_grams=product["unit_weight_grams"],
        )
        db_session.add(product_model)
        db_session.flush()
        db_session.add(
            CabinetInventory(
                cabinet_id=cabinet.id,
                product_id=product_model.id,
                sku=product["sku"],
                product_name=product["name"],
                unit_price=product["unit_price"],
                unit_weight_grams=product["unit_weight_grams"],
                quantity=quantity,
            )
        )
    db_session.commit()


def test_demo_catalog_uses_trained_ai_labels() -> None:
    assert AI_CLASS_TO_SKU == {
        "th_milk": "th_true_milk_110ml",
        "milo": "milo_180ml",
        "pepsi": "pepsi_can_330ml",
        "pocky": "pocky_strawberry_38g",
        "nabati": "nabati_cheese_50g",
    }


# ──────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────


def auth_headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_user(client, email: str, phone: str) -> dict:
    resp = client.post(
        "/api/v1/users",
        json={"email": email, "full_name": "Loadcell Test User", "phone_number": phone, "password": "StrongPass123"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def create_wallet(client, user_id: str) -> dict:
    resp = client.post(
        f"/api/v1/wallets/users/{user_id}",
        json={"currency": "VND"},
        headers=auth_headers(user_id),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def topup_wallet(client, user_id: str, amount: str, key: str) -> dict:
    resp = client.post(
        f"/api/v1/wallets/users/{user_id}/topup",
        json={"amount": amount, "description": "loadcell topup"},
        headers=with_idempotency(auth_headers(user_id), key),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def create_session_from_qr(client, user_id: str, cabinet_code: str, device_headers: dict) -> dict:
    """QR flow cũ (dùng chung cơ chế)."""
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user_id)
    token_resp = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
        headers=with_idempotency(auth_headers(user_id), f"qr-lc-{user_id}-{cabinet_code}"),
    )
    assert token_resp.status_code == 201, token_resp.text
    token = token_resp.json()["token"]

    sess_resp = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet_code},
        headers=with_idempotency(device_headers, f"sess-lc-{token}"),
    )
    assert sess_resp.status_code == 201, sess_resp.text
    return sess_resp.json()


def send_device_event(client, cabinet_id: str, session_id: str, event_type: str, device_headers: dict) -> None:
    resp = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": cabinet_id,
            "session_id": session_id,
            "device_type": "raspberry_pi",
            "device_code": device_headers.get("X-Device-Code", "PI-LC-TEST"),
            "event_type": event_type,
            "correlation_id": f"lc-{session_id}-{event_type}",
            "payload_json": {"event_type": event_type},
        },
        headers=with_idempotency(device_headers, f"lc-ev-{session_id}-{event_type}"),
    )
    assert resp.status_code == 201, f"device_event {event_type} failed: {resp.text}"


def push_temp_cart(
    client,
    session_id: str,
    device_headers: dict,
    items: list[dict],
    snapshot_version: str = "v1",
) -> dict:
    """Pi push temp-cart snapshot lên backend sau khi detect weight delta."""
    total_qty = sum(i["quantity"] for i in items)
    resp = client.post(
        "/api/v1/device-telemetry/temp-cart",
        json={
            "session_id": session_id,
            "snapshot_version": snapshot_version,
            "total_quantity": total_qty,
            "items": items,
        },
        headers=device_headers,
    )
    return resp


def finalize_cart(
    client,
    session_id: str,
    device_headers: dict,
    items: list[dict],
    key: str,
    source: str = "raspberry_pi_gateway",
    confidence: float = 0.90,
    note: str | None = None,
) -> dict:
    payload = {"source": source, "confidence": confidence, "items": items}
    if note:
        payload["note"] = note
    resp = client.post(
        f"/api/v1/sessions/{session_id}/finalize-cart",
        json=payload,
        headers=with_idempotency(device_headers, key),
    )
    return resp


def open_shopping_session(client, cabinet, user_id: str, device_headers: dict) -> dict:
    """Helper: bắt đầu session và đưa về trạng thái SHOPPING (door opened)."""
    session = create_session_from_qr(client, user_id, cabinet.cabinet_code, device_headers)
    cabinet_id = str(cabinet.id)
    session_id = session["id"]
    send_device_event(client, cabinet_id, session_id, "unlock_sent", device_headers)
    send_device_event(client, cabinet_id, session_id, "door_opened", device_headers)
    return session


# ══════════════════════════════════════════════════════════════════
# 1. Pi push temp-cart sau weight delta → backend lưu snapshot
# ══════════════════════════════════════════════════════════════════


class TestWeightDeltaTempCartPush:
    """Pi phát hiện weight delta → push temp-cart → backend lưu SessionCartSnapshot."""

    def test_push_temp_cart_single_item_persisted(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Pi detect 1 OJ (330g pickup) → push temp-cart v1 → backend lưu snapshot đúng.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-001")
        user = user_factory()
        session = open_shopping_session(client, cabinet, str(user.id), device_headers_for_cabinet(cabinet))

        items = [{"sku": "OJ-330", "name": "Orange Juice 330ml", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}]
        resp = push_temp_cart(client, session["id"], device_headers_for_cabinet(cabinet), items, "v1")

        assert resp.status_code == 200, resp.text
        snapshots = (
            db_session.query(SessionCartSnapshot)
            .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
            .all()
        )
        assert len(snapshots) == 1
        snap = snapshots[0]
        assert snap.source == "pi"
        assert snap.items_json[0]["sku"] == "OJ-330"
        assert snap.items_json[0]["quantity"] == 1
        assert Decimal(snap.total_amount) == Decimal("15000.00")

    def test_push_temp_cart_multiple_items(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Pi detect 2 OJ + 1 Water → push 1 snapshot với 2 items.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-002")
        user = user_factory()
        session = open_shopping_session(client, cabinet, str(user.id), device_headers_for_cabinet(cabinet))

        items = [
            {"sku": "OJ-330", "name": "OJ 330ml", "quantity": 2, "unit_price": 15000, "unit_weight_grams": 330.0},
            {"sku": "WAT-500", "name": "Water 500ml", "quantity": 1, "unit_price": 8000, "unit_weight_grams": 510.0},
        ]
        resp = push_temp_cart(client, session["id"], device_headers_for_cabinet(cabinet), items, "v2")

        assert resp.status_code == 200, resp.text
        snapshots = (
            db_session.query(SessionCartSnapshot)
            .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
            .all()
        )
        assert len(snapshots) == 1
        total = Decimal("2") * Decimal("15000") + Decimal("1") * Decimal("8000")
        assert Decimal(snapshots[0].total_amount) == total

    def test_push_temp_cart_multiple_versions_creates_multiple_snapshots(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Pi push v1 (1 OJ) → v2 (2 OJ) → backend có 2 snapshot riêng biệt.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-003")
        user = user_factory()
        session = open_shopping_session(client, cabinet, str(user.id), device_headers_for_cabinet(cabinet))
        dh = device_headers_for_cabinet(cabinet)

        items_v1 = [{"sku": "OJ-330", "name": "OJ", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}]
        items_v2 = [{"sku": "OJ-330", "name": "OJ", "quantity": 2, "unit_price": 15000, "unit_weight_grams": 330.0}]

        push_temp_cart(client, session["id"], dh, items_v1, "v1")
        push_temp_cart(client, session["id"], dh, items_v2, "v2")

        snapshots = (
            db_session.query(SessionCartSnapshot)
            .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
            .order_by(SessionCartSnapshot.created_at)
            .all()
        )
        assert len(snapshots) == 2
        assert Decimal(snapshots[0].total_amount) == Decimal("15000.00")
        assert Decimal(snapshots[1].total_amount) == Decimal("30000.00")

    def test_latest_temp_cart_endpoint_reflects_latest_state(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory
    ):
        """
        GET /device-telemetry/sessions/{id}/temp-cart → trả về snapshot mới nhất.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-004")
        user = user_factory()
        session = open_shopping_session(client, cabinet, str(user.id), device_headers_for_cabinet(cabinet))
        dh = device_headers_for_cabinet(cabinet)

        push_temp_cart(
            client, session["id"], dh,
            [{"sku": "OJ-330", "name": "OJ", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}],
            "v1",
        )
        push_temp_cart(
            client, session["id"], dh,
            [{"sku": "OJ-330", "name": "OJ", "quantity": 3, "unit_price": 15000, "unit_weight_grams": 330.0}],
            "v2",
        )

        latest_resp = client.get(
            f"/api/v1/device-telemetry/sessions/{session['id']}/temp-cart",
            headers=auth_headers(str(user.id)),
        )
        assert latest_resp.status_code == 200, latest_resp.text
        assert latest_resp.json()["subtotal"] == 45_000  # v2: 3 x 15000

    def test_push_temp_cart_requires_active_session(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory
    ):
        """
        Push temp-cart khi session chưa SHOPPING (chỉ ACTIVE/UNLOCKED) → vẫn accepted
        bởi vì Pi có thể push sớm ngay sau khi door open.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-005")
        user = user_factory()
        # Chỉ tạo session + unlock_sent, chưa door_opened
        session = create_session_from_qr(client, str(user.id), cabinet.cabinet_code, device_headers_for_cabinet(cabinet))
        send_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers_for_cabinet(cabinet))

        items = [{"sku": "OJ-330", "name": "OJ", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}]
        resp = push_temp_cart(client, session["id"], device_headers_for_cabinet(cabinet), items, "v1")
        # Backend không enforce session state trên temp-cart endpoint → 200
        assert resp.status_code == 200, resp.text


# ══════════════════════════════════════════════════════════════════
# 2. Full loadcell flow: SHOPPING → weight delta → finalize
# ══════════════════════════════════════════════════════════════════


class TestLoadcellFinalizeFlow:
    """Flow đầy đủ: session SHOPPING → Pi push temp-cart → door close → cart_ready → finalize."""

    def _setup_shopping_session(self, client, cabinet, user_id: str, dh: dict) -> dict:
        session = create_session_from_qr(client, user_id, cabinet.cabinet_code, dh)
        cid = str(cabinet.id)
        sid = session["id"]
        send_device_event(client, cid, sid, "unlock_sent", dh)
        send_device_event(client, cid, sid, "door_opened", dh)
        return session

    def test_weight_delta_to_finalize_single_oj(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Lấy hàng → Pi nhận weight delta → push temp-cart → door close → finalize.
        Cart snapshot source="pi" và finalize snapshot source="raspberry_pi_gateway" đều tồn tại.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-010")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = self._setup_shopping_session(client, cabinet, str(user.id), dh)
        sid = session["id"]
        cid = str(cabinet.id)

        # Pi detect 1 OJ pickup → push temp-cart
        weight_items = [
            {"sku": "OJ-330", "name": "Orange Juice 330ml", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}
        ]
        push_resp = push_temp_cart(client, sid, dh, weight_items, "v1")
        assert push_resp.status_code == 200

        # Door closed → cart_ready
        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        # Pi finalize với payload từ weight engine
        finalize_items = [
            {"sku": "OJ-330", "name": "Orange Juice 330ml", "unit_price": "15000.00", "quantity": 1}
        ]
        fin_resp = finalize_cart(
            client, sid, dh, finalize_items,
            key="lc-finalize-010",
            source="raspberry_pi_gateway",
            confidence=0.90,
            note="uncertain_events=0",
        )
        assert fin_resp.status_code == 201, fin_resp.text

        data = fin_resp.json()
        assert data["order"]["payment_status"] == "unpaid"
        assert data["order"]["status"] == "confirmed"
        assert Decimal(data["order"]["final_amount"]) == Decimal("15000.00")

        # Kiểm tra có cả 2 snapshots: pi (temp-cart) và pi_camera/raspberry_pi_gateway (finalize)
        snapshots = (
            db_session.query(SessionCartSnapshot)
            .filter(SessionCartSnapshot.session_id == UUID(sid))
            .all()
        )
        sources = {s.source for s in snapshots}
        assert "pi" in sources, f"Phải có snapshot từ temp-cart push. Got: {sources}"
        assert "raspberry_pi_gateway" in sources, f"Phải có snapshot từ finalize. Got: {sources}"

    def test_multiple_pickups_accumulated_correctly(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        User lấy 2 lần (v1: 1 OJ, v2: 2 OJ total) → finalize với 2 OJ → total 30k.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-011")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = self._setup_shopping_session(client, cabinet, str(user.id), dh)
        sid = session["id"]
        cid = str(cabinet.id)

        # Lấy lần 1: 1 OJ
        push_temp_cart(client, sid, dh,
                       [{"sku": "OJ-330", "name": "OJ", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}],
                       "v1")
        # Lấy lần 2: thêm 1 OJ nữa → total 2
        push_temp_cart(client, sid, dh,
                       [{"sku": "OJ-330", "name": "OJ", "quantity": 2, "unit_price": 15000, "unit_weight_grams": 330.0}],
                       "v2")

        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        fin_resp = finalize_cart(
            client, sid, dh,
            [{"sku": "OJ-330", "name": "OJ", "unit_price": "15000.00", "quantity": 2}],
            key="lc-finalize-011",
        )
        assert fin_resp.status_code == 201, fin_resp.text
        assert Decimal(fin_resp.json()["order"]["final_amount"]) == Decimal("30000.00")

    def test_finalize_with_source_raspberry_pi_gateway(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Finalize với source="raspberry_pi_gateway" → snapshot lưu đúng source + confidence.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-012")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = self._setup_shopping_session(client, cabinet, str(user.id), dh)
        sid = session["id"]
        cid = str(cabinet.id)

        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        fin_resp = finalize_cart(
            client, sid, dh,
            [{"sku": "SKU-100", "name": "Item A", "unit_price": "20000.00", "quantity": 1}],
            key="lc-finalize-012",
            source="raspberry_pi_gateway",
            confidence=0.85,
            note="uncertain_events=2",
        )
        assert fin_resp.status_code == 201, fin_resp.text

        snap = (
            db_session.query(SessionCartSnapshot)
            .filter(
                SessionCartSnapshot.session_id == UUID(sid),
                SessionCartSnapshot.source == "raspberry_pi_gateway",
            )
            .one()
        )
        assert snap.source == "raspberry_pi_gateway"
        assert Decimal(snap.confidence) == Decimal("0.8500")
        assert snap.items_json[0]["sku"] == "SKU-100"

    def test_session_status_is_pending_checkout_after_finalize(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Sau finalize → session vẫn PENDING_CHECKOUT (chưa thanh toán).
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-013")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = self._setup_shopping_session(client, cabinet, str(user.id), dh)
        sid = session["id"]
        cid = str(cabinet.id)

        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        fin_resp = finalize_cart(
            client, sid, dh,
            [{"sku": "SKU-X", "name": "X", "unit_price": "10000.00", "quantity": 1}],
            key="lc-finalize-013",
        )
        assert fin_resp.status_code == 201, fin_resp.text

        db_sess = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(sid)).one()
        assert db_sess.status == ShoppingSessionStatus.PENDING_CHECKOUT


# ══════════════════════════════════════════════════════════════════
# 3. Edge cases
# ══════════════════════════════════════════════════════════════════


class TestLoadcellEdgeCases:

    def test_finalize_without_temp_cart_push_still_works(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory
    ):
        """
        Pi finalize ngay mà không push temp-cart trước → vẫn tạo order được.
        (Pi có thể bỏ qua temp-cart push nếu mạng chập chờn)
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-020")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = create_session_from_qr(client, str(user.id), cabinet.cabinet_code, dh)
        cid = str(cabinet.id)
        sid = session["id"]

        send_device_event(client, cid, sid, "unlock_sent", dh)
        send_device_event(client, cid, sid, "door_opened", dh)
        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        fin_resp = finalize_cart(
            client, sid, dh,
            [{"sku": "SKU-Y", "name": "Y", "unit_price": "5000.00", "quantity": 1}],
            key="lc-finalize-020",
        )
        assert fin_resp.status_code == 201, fin_resp.text

    def test_temp_cart_push_without_session_returns_error(
        self, client, cabinet_factory, device_headers_for_cabinet
    ):
        """
        Push temp-cart với session_id không tồn tại → lỗi.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-021")
        dh = device_headers_for_cabinet(cabinet)

        resp = client.post(
            "/api/v1/device-telemetry/temp-cart",
            json={
                "session_id": "00000000-0000-0000-0000-000000000000",
                "snapshot_version": "v1",
                "total_quantity": 1,
                "items": [{"sku": "OJ-330", "name": "OJ", "quantity": 1, "unit_price": 15000, "unit_weight_grams": 330.0}],
            },
            headers=dh,
        )
        assert resp.status_code in (404, 422), f"Expected error, got {resp.status_code}: {resp.text}"

    def test_weight_telemetry_push_persisted(
        self, client, cabinet_factory, device_headers_for_cabinet
    ):
        """
        Pi push raw weight telemetry (current/stable/baseline) → backend lưu.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-022")
        dh = device_headers_for_cabinet(cabinet)

        resp = client.post(
            "/api/v1/device-telemetry/weight",
            json={
                "current_weight_g": 1670.0,    # baseline 1650 + 20g noise
                "stable_weight_g": 1650.0,
                "baseline_weight_g": 1650.0,
                "is_weight_stable": True,
            },
            headers=dh,
        )
        assert resp.status_code == 200, resp.text

    def test_weight_telemetry_after_pickup(
        self, client, cabinet_factory, device_headers_for_cabinet
    ):
        """
        Pi push weight sau khi user lấy hàng (giảm 330g) → backend nhận.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-023")
        dh = device_headers_for_cabinet(cabinet)

        # Baseline
        client.post(
            "/api/v1/device-telemetry/weight",
            json={"current_weight_g": 1650.0, "stable_weight_g": 1650.0, "baseline_weight_g": 1650.0, "is_weight_stable": True},
            headers=dh,
        )
        # Sau pickup 1 OJ (330g)
        resp = client.post(
            "/api/v1/device-telemetry/weight",
            json={
                "current_weight_g": 1320.0,
                "stable_weight_g": 1320.0,
                "baseline_weight_g": 1650.0,
                "is_weight_stable": True,
            },
            headers=dh,
        )
        assert resp.status_code == 200, resp.text


# ══════════════════════════════════════════════════════════════════
# 4. Cân loadcell thật + payment E2E
# ══════════════════════════════════════════════════════════════════


class TestLoadcellPaymentE2E:
    """
    Full E2E: loadcell detect → finalize → thanh toán ví → session COMPLETED.
    """

    def test_loadcell_flow_with_payment(
        self, client, cabinet_factory, device_headers_for_cabinet, user_factory, db_session
    ):
        """
        Happy path đầy đủ với loadcell:
        Lấy hàng → push temp-cart (pi) → finalize (raspberry_pi_gateway) → pay → COMPLETED.
        """
        cabinet = cabinet_factory(cabinet_code="CAB-LC-030")
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        create_wallet(client, str(user.id))
        topup_wallet(client, str(user.id), "100000.00", f"topup-lc-{user.id}")

        # Session → SHOPPING
        session = create_session_from_qr(client, str(user.id), cabinet.cabinet_code, dh)
        sid = session["id"]
        cid = str(cabinet.id)
        send_device_event(client, cid, sid, "unlock_sent", dh)
        send_device_event(client, cid, sid, "door_opened", dh)

        # Pi detect 2 OJ, push temp-cart
        push_resp = push_temp_cart(
            client, sid, dh,
            [{"sku": "OJ-330", "name": "OJ 330ml", "quantity": 2, "unit_price": 15000, "unit_weight_grams": 330.0}],
            "v1",
        )
        assert push_resp.status_code == 200

        # Door closed, cart_ready
        send_device_event(client, cid, sid, "door_closed", dh)
        send_device_event(client, cid, sid, "cart_ready", dh)

        # Pi finalize
        fin_resp = finalize_cart(
            client, sid, dh,
            [{"sku": "OJ-330", "name": "OJ 330ml", "unit_price": "15000.00", "quantity": 2}],
            key="lc-finalize-030",
            source="raspberry_pi_gateway",
            confidence=0.90,
            note="uncertain_events=0",
        )
        assert fin_resp.status_code == 201, fin_resp.text
        order_id = fin_resp.json()["order"]["id"]
        assert Decimal(fin_resp.json()["order"]["final_amount"]) == Decimal("30000.00")

        # Thanh toán
        pay_resp = client.post(
            f"/api/v1/payments/orders/{order_id}/pay",
            json={"description": "Loadcell flow payment"},
            headers=with_idempotency(auth_headers(str(user.id)), f"pay-lc-{order_id}"),
        )
        assert pay_resp.status_code == 200, pay_resp.text

        # Verify session COMPLETED
        sess_resp = client.get(f"/api/v1/sessions/{sid}", headers=auth_headers(str(user.id)))
        assert sess_resp.status_code == 200
        assert sess_resp.json()["status"] == "completed"

        # Verify cả 2 snapshot sources
        snapshots = (
            db_session.query(SessionCartSnapshot)
            .filter(SessionCartSnapshot.session_id == UUID(sid))
            .all()
        )
        sources = {s.source for s in snapshots}
        assert "pi" in sources
        assert "raspberry_pi_gateway" in sources


class TestProductTakeReturnFlow:
    def test_product_take_return_flow_uses_inventory_as_source_of_truth(
        self,
        client,
        cabinet_factory,
        device_headers_for_cabinet,
        user_factory,
        db_session,
    ):
        cabinet = cabinet_factory(cabinet_code="CAB-PRODUCT-001")
        seed_demo_inventory(db_session, cabinet)
        user = user_factory()
        dh = device_headers_for_cabinet(cabinet)
        session = open_shopping_session(client, cabinet, str(user.id), dh)
        sid = session["id"]

        catalog_response = client.get(
            f"/api/v1/cabinets/code/{cabinet.cabinet_code}/inventory",
            headers=auth_headers(str(user.id)),
        )
        assert catalog_response.status_code == 200, catalog_response.text
        assert {item["sku"] for item in catalog_response.json()["items"]} == {
            product["sku"] for product in DEMO_PRODUCTS
        }

        def device_item(sku: str) -> dict:
            return {
                "sku": sku,
                "name": "untrusted device name",
                "quantity": 1,
                "unit_price": 1,
                "unit_weight_grams": 1,
            }

        snapshots = [
            [device_item("milo_180ml")],
            [device_item("milo_180ml"), device_item("pepsi_can_330ml")],
            [device_item("milo_180ml"), device_item("pepsi_can_330ml"), device_item("pocky_strawberry_38g")],
            [device_item("milo_180ml"), device_item("pocky_strawberry_38g")],
        ]
        for version, items in enumerate(snapshots, start=1):
            response = push_temp_cart(client, sid, dh, items, f"product-v{version}")
            assert response.status_code == 200, response.text

        live_cart = client.get(
            f"/api/v1/device-telemetry/sessions/{sid}/temp-cart",
            headers=auth_headers(str(user.id)),
        )
        assert live_cart.status_code == 200, live_cart.text
        assert live_cart.json()["subtotal"] == 24_000
        assert [(item["sku"], item["name"]) for item in live_cart.json()["items"]] == [
            ("milo_180ml", "Milo 180ml"),
            ("pocky_strawberry_38g", "Pocky dâu 38g"),
        ]

        # A backend restart can clear memory; the current cart remains readable from DB.
        temp_cart_telemetry_store.clear_session(UUID(sid))
        persisted_cart = client.get(
            f"/api/v1/device-telemetry/sessions/{sid}/temp-cart",
            headers=auth_headers(str(user.id)),
        )
        assert persisted_cart.status_code == 200, persisted_cart.text
        assert persisted_cart.json()["snapshot_version"] == "product-v4"
        assert persisted_cart.json()["subtotal"] == 24_000

        send_device_event(client, str(cabinet.id), sid, "door_closed", dh)
        send_device_event(client, str(cabinet.id), sid, "cart_ready", dh)
        finalized = finalize_cart(
            client,
            sid,
            dh,
            [
                {"sku": "milo_180ml", "name": "spoofed", "quantity": 1, "unit_price": "1.00"},
                {"sku": "pocky_strawberry_38g", "name": "spoofed", "quantity": 1, "unit_price": "1.00"},
            ],
            key="product-finalize-001",
        )
        assert finalized.status_code == 201, finalized.text
        order = finalized.json()["order"]
        assert Decimal(order["final_amount"]) == Decimal("24000.00")
        assert [(item["sku_snapshot"], item["product_name_snapshot"]) for item in order["items"]] == [
            ("milo_180ml", "Milo 180ml"),
            ("pocky_strawberry_38g", "Pocky dâu 38g"),
        ]

        inventory = {
            item.sku: item.quantity
            for item in db_session.query(CabinetInventory)
            .filter(CabinetInventory.cabinet_id == cabinet.id)
            .all()
        }
        assert inventory["milo_180ml"] == 9
        assert inventory["pocky_strawberry_38g"] == 9
        assert inventory["pepsi_can_330ml"] == 10

        stored_cart = (
            db_session.query(SessionCart)
            .filter(SessionCart.session_id == UUID(sid))
            .one()
        )
        assert stored_cart.status == "finalized"
        assert stored_cart.total_quantity == 2

        sale_movements = (
            db_session.query(InventoryMovement)
            .filter(
                InventoryMovement.session_id == UUID(sid),
                InventoryMovement.movement_type == "sale",
            )
            .all()
        )
        assert {(movement.product.sku, movement.quantity_delta) for movement in sale_movements} == {
            ("milo_180ml", -1),
            ("pocky_strawberry_38g", -1),
        }
