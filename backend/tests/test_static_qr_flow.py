"""
Tests cho Static QR Cabinet Unlock Flow.

Flow: User scan QR tĩnh trên tủ → App gọi POST /sessions/request-unlock
      → Backend tạo session AUTHORIZED → Pi polling GET /device/pending-unlock
      → Pi gửi UNLOCK qua UART → ESP32 mở cửa.
"""
import pytest


def _device_headers_for(cabinet) -> dict[str, str]:
    """Helper tạo device auth headers khớp với conftest.build_test_device_key."""
    cabinet_code = cabinet.cabinet_code
    device_code = f"PI-{cabinet_code}"
    device_key = f"test-key-{cabinet_code.lower()}"
    return {
        "X-Device-Code": device_code,
        "X-Device-Key": device_key,
    }


def test_request_unlock_success(client, cabinet_factory, funded_user_factory, auth_headers_for_user):
    """User login + scan QR tĩnh → session AUTHORIZED được tạo."""
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-001")
    user = funded_user_factory()

    response = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(user),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["cabinet_code"] == "CAB-SQR-001"
    assert data["status"] == "authorized"
    assert "session_id" in data
    assert "session_code" in data
    assert data["session_code"].startswith("SES-")


def test_request_unlock_no_auth_returns_401(client, cabinet_factory):
    """Không có Bearer token → 401."""
    cabinet_factory(cabinet_code="CAB-SQR-002")

    response = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": "CAB-SQR-002"},
    )

    assert response.status_code == 401


def test_request_unlock_cabinet_not_found_returns_404(client, funded_user_factory, auth_headers_for_user):
    """Cabinet không tồn tại → 404."""
    user = funded_user_factory()

    response = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": "CAB-NONEXISTENT"},
        headers=auth_headers_for_user(user),
    )

    assert response.status_code == 404


def test_request_unlock_conflict_user_has_active_session(
    client, cabinet_factory, funded_user_factory, auth_headers_for_user
):
    """User đã có session đang chạy → 409."""
    cabinet1 = cabinet_factory(cabinet_code="CAB-SQR-003")
    cabinet2 = cabinet_factory(cabinet_code="CAB-SQR-004")
    user = funded_user_factory()
    headers = auth_headers_for_user(user)

    # Tạo session đầu tiên
    first = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet1.cabinet_code},
        headers=headers,
    )
    assert first.status_code == 201

    # Cố tạo session thứ hai với cùng user → 409
    second = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet2.cabinet_code},
        headers=headers,
    )
    assert second.status_code == 409
    assert "active shopping session" in second.json()["detail"].lower()


def test_request_unlock_conflict_cabinet_already_busy(
    client, cabinet_factory, funded_user_factory, auth_headers_for_user
):
    """Cabinet đang có session active → 409."""
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-005")
    user1 = funded_user_factory()
    user2 = funded_user_factory()

    # User 1 tạo session
    first = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(user1),
    )
    assert first.status_code == 201

    # User 2 cố dùng cùng cabinet → 409
    second = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(user2),
    )
    assert second.status_code == 409
    assert "cabinet already has an active" in second.json()["detail"].lower()


# ──────────────────────────────────────────────
# GET /api/v1/device/pending-unlock
# ──────────────────────────────────────────────





def test_device_pending_unlock_returns_session(
    client, cabinet_factory, funded_user_factory, auth_headers_for_user
):
    """Pi gọi endpoint sau khi user scan QR → nhận được session AUTHORIZED."""
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-006")
    user = funded_user_factory()

    # App tạo session
    create_resp = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(user),
    )
    assert create_resp.status_code == 201
    expected_session_id = create_resp.json()["session_id"]

    # Pi polling
    poll_resp = client.get(
        "/api/v1/device/pending-unlock",
        headers=_device_headers_for(cabinet),
    )

    assert poll_resp.status_code == 200
    data = poll_resp.json()
    assert data is not None
    assert data["session_id"] == expected_session_id
    assert data["cabinet_code"] == cabinet.cabinet_code
    assert "session_code" in data
    assert "user_id" in data


def test_device_pending_unlock_no_session_returns_null(client, cabinet_factory):
    """Không có session nào đang chờ → trả về null."""
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-007")

    response = client.get(
        "/api/v1/device/pending-unlock",
        headers=_device_headers_for(cabinet),
    )

    assert response.status_code == 200
    assert response.json() is None


def test_device_pending_unlock_no_device_auth_returns_401(client, cabinet_factory):
    """Không có X-Device-Code/Key headers → 401."""
    cabinet_factory(cabinet_code="CAB-SQR-008")

    response = client.get("/api/v1/device/pending-unlock")

    assert response.status_code == 401


def test_device_current_session_recovers_shopping_session(
    client, cabinet_factory, funded_user_factory, auth_headers_for_user
):
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-RECOVERY")
    user = funded_user_factory()
    device_headers = _device_headers_for(cabinet)

    create_response = client.post(
        "/api/v1/sessions/request-unlock",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(user),
    )
    assert create_response.status_code == 201
    session_id = create_response.json()["session_id"]

    event_response = client.post(
        "/api/v1/device-events",
        json={
            "cabinet_id": str(cabinet.id),
            "session_id": session_id,
            "device_type": "raspberry_pi",
            "device_code": f"PI-{cabinet.cabinet_code}",
            "event_type": "unlock_sent",
            "correlation_id": "recover-shopping-session",
            "payload_json": {},
        },
        headers={**device_headers, "Idempotency-Key": "recover-shopping-session"},
    )
    assert event_response.status_code == 201

    response = client.get(
        "/api/v1/device/current-session",
        headers=device_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "session_id": session_id,
        "session_code": create_response.json()["session_code"],
        "user_id": str(user.id),
        "cabinet_id": str(cabinet.id),
        "cabinet_code": cabinet.cabinet_code,
        "status": "shopping",
    }


def test_device_pending_unlock_only_returns_authorized_status(
    client, cabinet_factory, funded_user_factory, auth_headers_for_user
):
    """
    Chỉ trả về session AUTHORIZED — không trả về session đã ACTIVE/SHOPPING/v.v.
    Đảm bảo Pi không unlock lại cabinet đang mở.
    """
    cabinet = cabinet_factory(cabinet_code="CAB-SQR-009")
    user = funded_user_factory()

    # Tạo session qua mock endpoint (tạo session ACTIVE, không phải AUTHORIZED)
    open_resp = client.post(
        "/api/v1/sessions/open",
        json={"cabinet_id": cabinet.cabinet_code},
        headers=auth_headers_for_user(user),
    )
    assert open_resp.status_code == 201

    # Pi polling → không có session AUTHORIZED nào
    poll_resp = client.get(
        "/api/v1/device/pending-unlock",
        headers=_device_headers_for(cabinet),
    )
    assert poll_resp.status_code == 200
    assert poll_resp.json() is None
