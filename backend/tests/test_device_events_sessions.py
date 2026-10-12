from decimal import Decimal
from uuid import UUID

from app.core.security import create_access_token
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.user import UserRole


def auth_headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Device Event User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_wallet(client, user_id: str):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}",
        json={"currency": "VND"},
        headers=auth_headers(user_id),
    )
    assert response.status_code == 201
    return response.json()


def topup_wallet(client, user_id: str, amount: str):
    response = client.post(
        f"/api/v1/wallets/users/{user_id}/topup",
        json={"amount": amount, "description": "Device flow top-up"},
        headers=with_idempotency(auth_headers(user_id), f"topup-{user_id}-{amount}"),
    )
    assert response.status_code == 200
    return response.json()


def create_session_from_qr(client, user_id: str, cabinet_code: str, device_headers: dict[str, str]):
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user_id)
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"user_id": user_id, "cabinet_code": cabinet_code},
        headers=with_idempotency(auth_headers(user_id), f"qr-{user_id}-{cabinet_code}"),
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]

    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet_code},
        headers=with_idempotency(device_headers, f"session-{token}"),
    )
    assert session_response.status_code == 201
    return session_response.json()


def create_device_event(
    client,
    cabinet_id: str,
    session_id: str | None,
    event_type: str,
    device_headers: dict[str, str],
    correlation_id: str | None = None,
    payload_json: dict | None = None,
):
    payload = {
        "cabinet_id": cabinet_id,
        "session_id": session_id,
        "device_type": "raspberry_pi",
        "device_code": "PI-001",
        "event_type": event_type,
        "correlation_id": correlation_id,
        "payload_json": payload_json or {"event_type": event_type},
    }
    key = correlation_id or f"event-{cabinet_id}-{session_id}-{event_type}"
    return client.post("/api/v1/device-events", json=payload, headers=with_idempotency(device_headers, key))


def finalize_cart(client, session_id: str, device_headers: dict[str, str], key: str = "device-online-001"):
    return client.post(
        f"/api/v1/sessions/{session_id}/finalize-cart",
        json={
            "source": "pi_camera",
            "confidence": 0.97,
            "items": [
                {
                    "sku": "SKU-100",
                    "name": "Orange Juice",
                    "unit_price": "25000.00",
                    "quantity": 2,
                }
            ],
        },
        headers=with_idempotency(device_headers, key),
    )


def test_create_device_event_success(client, cabinet_factory, device_headers):
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-001")

    response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": cabinet.id.hex if hasattr(cabinet.id, "hex") else str(cabinet.id),
            "device_type": "raspberry_pi",
            "device_code": "PI-ONLINE-01",
            "event_type": "device_online",
            "payload_json": {"ip": "192.168.1.50"},
        },
        headers=with_idempotency(device_headers, "device-online-001"),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["cabinet_id"] == str(cabinet.id)
    assert data["event_type"] == "device_online"
    assert data["session_id"] is None


def test_create_device_event_with_device_bound_credentials_success(client, cabinet_factory, device_headers_for_cabinet):
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-012")

    response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": str(cabinet.id),
            "device_type": "raspberry_pi",
            "device_code": cabinet.device_code,
            "event_type": "device_online",
            "correlation_id": "dev-online-1",
            "payload_json": {"ip": "192.168.1.60"},
        },
        headers=with_idempotency(device_headers_for_cabinet(cabinet), "device-bound-online-001"),
    )

    assert response.status_code == 201
    assert response.json()["cabinet_id"] == str(cabinet.id)


def test_weight_telemetry_is_persisted_and_queryable(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    cabinet = cabinet_factory(cabinet_code="CAB-TEL-001")
    admin = user_factory(email="telemetry-admin@example.com", role=UserRole.ADMIN)

    response = client.post(
        "/api/v1/device-telemetry/weight",
        json={
            "current_weight_g": 1234.5,
            "stable_weight_g": 1230.0,
            "baseline_weight_g": 1500.0,
            "is_weight_stable": True,
        },
        headers=device_headers_for_cabinet(cabinet),
    )
    read_response = client.get(
        f"/api/v1/device-telemetry/devices/{cabinet.id}/raw",
        headers=auth_headers_for_user(admin),
    )
    rows = db_session.query(DeviceTelemetryRaw).filter(DeviceTelemetryRaw.cabinet_id == cabinet.id).all()

    assert response.status_code == 200
    assert len(rows) == 1
    assert rows[0].sensor_type == "weight"
    assert Decimal(rows[0].raw_value) == Decimal("1234.5000")
    assert Decimal(rows[0].normalized_value) == Decimal("1230.0000")
    assert rows[0].payload_json["current_weight_g"] == 1234.5
    assert read_response.status_code == 200
    assert read_response.json()["total"] == 1
    assert read_response.json()["items"][0]["sensor_type"] == "weight"


def test_session_telemetry_read_endpoint_requires_admin_or_operator(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    auth_headers_for_user,
):
    cabinet = cabinet_factory(cabinet_code="CAB-TEL-002")
    customer = user_factory(email="telemetry-customer@example.com", role=UserRole.USER)

    write_response = client.post(
        "/api/v1/device-telemetry/hardware-status",
        json={"is_online": True, "door_state": "closed", "lock_state": "locked"},
        headers=device_headers_for_cabinet(cabinet),
    )
    read_response = client.get(
        f"/api/v1/device-telemetry/devices/{cabinet.id}/raw",
        headers=auth_headers_for_user(customer),
    )

    assert write_response.status_code == 200
    assert read_response.status_code == 403
    assert read_response.json()["detail"] == "Admin or operator access is required."


def test_temp_cart_is_persisted_and_latest_cache_still_works(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    auth_headers_for_user,
    db_session,
):
    user = create_user(client, "temp-cart-persist@example.com", "0905000016")
    cabinet = cabinet_factory(cabinet_code="CAB-TEL-003")
    admin = user_factory(email="cart-snapshot-admin@example.com", role=UserRole.ADMIN)
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers_for_cabinet(cabinet))

    response = client.post(
        "/api/v1/device-telemetry/temp-cart",
        json={
            "session_id": session["id"],
            "snapshot_version": "v1",
            "total_quantity": 2,
            "items": [
                {
                    "sku": "SKU-100",
                    "name": "Orange Juice",
                    "quantity": 2,
                    "unit_price": 25000,
                    "unit_weight_grams": 350.0,
                }
            ],
        },
        headers=device_headers_for_cabinet(cabinet),
    )
    latest_response = client.get(
        f"/api/v1/device-telemetry/sessions/{session['id']}/temp-cart",
        headers=auth_headers(user["id"]),
    )
    snapshots_response = client.get(
        f"/api/v1/sessions/{session['id']}/cart-snapshots",
        headers=auth_headers_for_user(admin),
    )
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )

    assert response.status_code == 200
    assert latest_response.status_code == 200
    assert latest_response.json()["subtotal"] == 50000
    assert len(snapshots) == 1
    assert snapshots[0].source == "pi"
    assert Decimal(snapshots[0].total_amount) == Decimal("50000.00")
    assert snapshots[0].items_json[0]["sku"] == "SKU-100"
    assert snapshots_response.status_code == 200
    assert snapshots_response.json()["total"] == 1
    assert snapshots_response.json()["items"][0]["source"] == "pi"


def test_duplicate_device_event_correlation_id_returns_existing_event(client, cabinet_factory, device_headers):
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-013")

    first_response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": str(cabinet.id),
            "device_type": "raspberry_pi",
            "device_code": "PI-ONLINE-02",
            "event_type": "device_online",
            "correlation_id": "event-duplicate-1",
            "payload_json": {"ip": "192.168.1.70"},
        },
        headers=with_idempotency(device_headers, "device-duplicate-correlation"),
    )
    second_response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": str(cabinet.id),
            "device_type": "raspberry_pi",
            "device_code": "PI-ONLINE-02",
            "event_type": "device_online",
            "correlation_id": "event-duplicate-1",
            "payload_json": {"ip": "192.168.1.70"},
        },
        headers=with_idempotency(device_headers, "device-duplicate-correlation"),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] == first_response.json()["id"]


def test_invalid_device_event_type_should_fail(client, cabinet_factory, device_headers):
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-002")

    response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": str(cabinet.id),
            "device_type": "raspberry_pi",
            "device_code": "PI-BAD-01",
            "event_type": "bad_event_type",
            "payload_json": {},
        },
        headers=with_idempotency(device_headers, "device-invalid-type"),
    )

    assert response.status_code == 422


def test_door_opened_updates_session_correctly(client, cabinet_factory, device_headers):
    user = create_user(client, "door-open@example.com", "0905000001")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-003")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    unlock_response = create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers)
    assert unlock_response.status_code == 201

    door_open_response = create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers)
    assert door_open_response.status_code == 201

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    data = session_response.json()
    assert data["status"] == "shopping"
    assert data["opened_at"] is not None


def test_door_closed_updates_session_correctly(client, cabinet_factory, device_headers):
    user = create_user(client, "door-close@example.com", "0905000002")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-004")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201

    door_close_response = create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers)
    assert door_close_response.status_code == 201

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    data = session_response.json()
    assert data["status"] == "pending_checkout"
    assert data["closed_at"] is not None


def test_door_closed_with_empty_cart_completes_session(client, cabinet_factory, device_headers):
    user = create_user(client, "door-close-empty@example.com", "0905000092")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-004-EMPTY")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201

    door_close_response = create_device_event(
        client,
        str(cabinet.id),
        session["id"],
        "door_closed",
        device_headers,
        payload_json={"empty_cart": True},
    )
    assert door_close_response.status_code == 201

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    data = session_response.json()
    assert data["status"] == "completed"
    assert data["closed_at"] is not None
    assert data["completed_at"] is not None


def test_invalid_event_ordering_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "event-order@example.com", "0905000003")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-005")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    response = create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "door_closed is only valid after the cabinet has been unlocked or shopping."


def test_finalize_cart_success(client, cabinet_factory, device_headers):
    user = create_user(client, "finalize-success@example.com", "0905000004")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-006")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    response = finalize_cart(client, session["id"], device_headers)

    assert response.status_code == 201
    data = response.json()
    assert data["order"]["session_id"] == session["id"]
    assert data["order"]["payment_status"] == "unpaid"
    assert data["order"]["status"] == "confirmed"
    assert data["session"]["status"] == "pending_checkout"
    assert Decimal(data["order"]["final_amount"]) == Decimal("50000.00")


def test_finalize_cart_creates_cart_snapshot(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "finalize-snapshot@example.com", "0905000014")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-018")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    response = finalize_cart(client, session["id"], device_headers, "finalize-snapshot-1")

    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )

    assert response.status_code == 201
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    assert snapshot.source == "pi_camera"
    assert Decimal(snapshot.total_amount) == Decimal("50000.00")
    assert Decimal(snapshot.confidence) == Decimal("0.9700")
    assert snapshot.review_required is False
    assert snapshot.items_json == [
        {
            "product_id": None,
            "sku": "SKU-100",
            "name": "Orange Juice",
            "unit_price": "25000.00",
            "quantity": 2,
        }
    ]


def test_finalize_cart_with_empty_cart_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "finalize-empty@example.com", "0905000005")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-007")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    response = client.post(
        f"/api/v1/sessions/{session['id']}/finalize-cart",
        json={"items": []},
        headers=device_headers,
    )

    assert response.status_code == 422


def test_duplicate_finalize_cart_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "finalize-duplicate@example.com", "0905000006")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-008")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    first_response = finalize_cart(client, session["id"], device_headers)
    second_response = client.post(
        f"/api/v1/sessions/{session['id']}/finalize-cart",
        json={
            "source": "pi_camera",
            "confidence": 0.97,
            "items": [
                {
                    "sku": "SKU-100",
                    "name": "Orange Juice",
                    "unit_price": "25000.00",
                    "quantity": 2,
                }
            ],
        },
        headers=with_idempotency(device_headers, f"finalize-retry-different-{session['id']}"),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "An order already exists for this shopping session."


def test_finalize_cart_with_idempotency_key_returns_existing_order(client, cabinet_factory, device_headers):
    user = create_user(client, "finalize-idempotent@example.com", "0905000010")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-014")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    first_response = client.post(
        f"/api/v1/sessions/{session['id']}/finalize-cart",
        json={
            "source": "pi_camera",
            "confidence": 0.97,
            "items": [
                {
                    "sku": "SKU-100",
                    "name": "Orange Juice",
                    "unit_price": "25000.00",
                    "quantity": 2,
                }
            ],
        },
        headers=with_idempotency(device_headers, "finalize-duplicate-1"),
    )
    second_response = client.post(
        f"/api/v1/sessions/{session['id']}/finalize-cart",
        json={
            "source": "pi_camera",
            "confidence": 0.97,
            "items": [
                {
                    "sku": "SKU-100",
                    "name": "Orange Juice",
                    "unit_price": "25000.00",
                    "quantity": 2,
                }
            ],
        },
        headers=with_idempotency(device_headers, "finalize-duplicate-1"),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["order"]["id"] == first_response.json()["order"]["id"]


def test_finalize_cart_idempotent_retry_does_not_duplicate_cart_snapshot(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "finalize-snapshot-idempotent@example.com", "0905000015")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-019")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    first_response = finalize_cart(client, session["id"], device_headers, "finalize-snapshot-idempotent-1")
    second_response = finalize_cart(client, session["id"], device_headers, "finalize-snapshot-idempotent-1")
    snapshots = (
        db_session.query(SessionCartSnapshot)
        .filter(SessionCartSnapshot.session_id == UUID(session["id"]))
        .all()
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert len(snapshots) == 1


def test_finalize_cart_for_invalid_session_state_should_fail(client, cabinet_factory, device_headers):
    user = create_user(client, "finalize-invalid@example.com", "0905000007")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-009")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    response = finalize_cart(client, session["id"], device_headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "Shopping session is not ready for cart finalization."


def test_finalize_cart_for_completed_session_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "finalize-completed@example.com", "0905000011")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-015")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    db_session_obj = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(session["id"])).one()
    db_session_obj.status = ShoppingSessionStatus.COMPLETED
    db_session.add(db_session_obj)
    db_session.commit()

    response = finalize_cart(client, session["id"], device_headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "Shopping session is not ready for cart finalization."


def test_finalize_cart_for_cancelled_or_failed_session_should_fail(client, cabinet_factory, device_headers, db_session):
    user = create_user(client, "finalize-terminal@example.com", "0905000012")
    cancelled_cabinet = cabinet_factory(cabinet_code="CAB-DEV-016")
    failed_cabinet = cabinet_factory(cabinet_code="CAB-DEV-017")
    cancelled_session = create_session_from_qr(client, user["id"], cancelled_cabinet.cabinet_code, device_headers)

    db_cancelled_session = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(cancelled_session["id"])).one()
    db_cancelled_session.status = ShoppingSessionStatus.CANCELLED
    db_session.add(db_cancelled_session)
    db_session.commit()

    failed_user = create_user(client, "finalize-failed@example.com", "0905000013")
    failed_session = create_session_from_qr(client, failed_user["id"], failed_cabinet.cabinet_code, device_headers)
    db_failed_session = db_session.query(ShoppingSession).filter(ShoppingSession.id == UUID(failed_session["id"])).one()
    db_failed_session.status = ShoppingSessionStatus.FAILED
    db_session.add(db_failed_session)
    db_session.commit()

    cancelled_response = finalize_cart(client, cancelled_session["id"], device_headers, "finalize-cancelled-terminal")
    failed_response = finalize_cart(client, failed_session["id"], device_headers, "finalize-failed-terminal")

    assert cancelled_response.status_code == 409
    assert cancelled_response.json()["detail"] == "Shopping session is not ready for cart finalization."
    assert failed_response.status_code == 409
    assert failed_response.json()["detail"] == "Shopping session is not ready for cart finalization."


def test_payment_success_completes_session(client, cabinet_factory, device_headers):
    user = create_user(client, "session-pay-success@example.com", "0905000008")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-010")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    finalize_response = finalize_cart(client, session["id"], device_headers)
    assert finalize_response.status_code == 201
    order_id = finalize_response.json()["order"]["id"]

    payment_response = client.post(
        f"/api/v1/payments/orders/{order_id}/pay",
        json={"description": "Finalize flow payment"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order_id}"),
    )
    assert payment_response.status_code == 200

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    assert session_response.json()["status"] == "completed"


def test_payment_failure_does_not_incorrectly_complete_session(client, cabinet_factory, device_headers):
    user = create_user(client, "session-pay-fail@example.com", "0905000009")
    cabinet = cabinet_factory(cabinet_code="CAB-DEV-011")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "50000.00")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert create_device_event(client, str(cabinet.id), session["id"], "unlock_sent", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_opened", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "door_closed", device_headers).status_code == 201
    assert create_device_event(client, str(cabinet.id), session["id"], "cart_ready", device_headers).status_code == 201

    finalize_response = client.post(f"/api/v1/sessions/{session['id']}/finalize-cart",
        headers=with_idempotency(device_headers, "insufficient-cart"),
        json={"items": [{"sku": "BANANA-BOX", "name": "Chuối", "unit_price": "25000", "quantity": 3}]})
    assert finalize_response.status_code == 201
    order_id = finalize_response.json()["order"]["id"]

    payment_response = client.post(
        f"/api/v1/payments/orders/{order_id}/pay",
        json={"description": "Should fail"},
        headers=with_idempotency(auth_headers(user["id"]), f"pay-{order_id}"),
    )
    assert payment_response.status_code == 400
    assert payment_response.json()["detail"] == "Insufficient wallet balance."

    session_response = client.get(
        f"/api/v1/sessions/{session['id']}", headers=auth_headers(user["id"])
    )
    assert session_response.status_code == 200
    assert session_response.json()["status"] == "pending_checkout"
