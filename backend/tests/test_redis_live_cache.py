from uuid import UUID

from app.core.security import create_access_token
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.models.user import UserRole
from app.services.live_cache_service import LiveCacheService


def auth_headers_for(user) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


def create_user(client, email: str, phone_number: str):
    response = client.post(
        "/api/v1/users",
        json={
            "email": email,
            "full_name": "Redis Live User",
            "phone_number": phone_number,
            "password": "StrongPass123",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_session(client, user_id: str, cabinet_code: str, device_headers: dict[str, str]):
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user_id)
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"cabinet_code": cabinet_code},
        headers={
            "Authorization": f"Bearer {create_access_token(user_id)}",
            "Idempotency-Key": f"redis-qr-{user_id}-{cabinet_code}",
        },
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]
    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet_code},
        headers={**device_headers, "Idempotency-Key": f"redis-session-{token}"},
    )
    assert session_response.status_code == 201
    return session_response.json()


def test_live_cache_service_noops_when_redis_disabled(monkeypatch):
    monkeypatch.setattr("app.services.live_cache_service.settings.REDIS_ENABLED", False)

    cache = LiveCacheService()

    assert cache.set_latest_hardware_status("device-1", {"is_online": True}) is False
    assert cache.get_latest_hardware_status("device-1") is None
    assert cache.health() == {"enabled": False, "healthy": False, "status": "disabled"}


def test_live_cache_service_uses_json_helpers_with_ttl(monkeypatch):
    calls = {}

    def fake_set(key, value, *, ttl_seconds):
        calls["set"] = (key, value, ttl_seconds)
        return True

    def fake_get(key):
        calls["get"] = key
        return {"is_online": True}

    monkeypatch.setattr("app.services.live_cache_service.redis_set_json", fake_set)
    monkeypatch.setattr("app.services.live_cache_service.redis_get_json", fake_get)

    cache = LiveCacheService(key_prefix="test", ttl_seconds=42)

    assert cache.set_latest_hardware_status("device-1", {"is_online": True}) is True
    assert calls["set"] == ("test:device:device-1:hardware_status", {"is_online": True}, 42)
    assert cache.get_latest_hardware_status("device-1") == {"is_online": True}
    assert calls["get"] == "test:device:device-1:hardware_status"


def test_redis_failure_does_not_break_weight_telemetry_persistence(
    monkeypatch,
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    db_session,
):
    monkeypatch.setattr("app.services.live_cache_service.redis_set_json", lambda *_, **__: False)
    cabinet = cabinet_factory(cabinet_code="CAB-REDIS-001")

    response = client.post(
        "/api/v1/device-telemetry/weight",
        json={"current_weight_g": 123.4, "stable_weight_g": 120.0, "is_weight_stable": True},
        headers=device_headers_for_cabinet(cabinet),
    )
    rows = db_session.query(DeviceTelemetryRaw).filter(DeviceTelemetryRaw.cabinet_id == cabinet.id).all()

    assert response.status_code == 200
    assert len(rows) == 1
    assert rows[0].sensor_type == "weight"


def test_temp_cart_persistence_continues_when_redis_cache_write_fails(
    monkeypatch,
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    db_session,
):
    monkeypatch.setattr("app.services.live_cache_service.redis_set_json", lambda *_, **__: False)
    user = create_user(client, "redis-temp-cart@example.com", "0918000001")
    cabinet = cabinet_factory(cabinet_code="CAB-REDIS-002")
    session = create_session(client, user["id"], cabinet.cabinet_code, device_headers_for_cabinet(cabinet))

    response = client.post(
        "/api/v1/device-telemetry/temp-cart",
        json={
            "session_id": session["id"],
            "snapshot_version": "v1",
            "total_quantity": 1,
            "items": [
                {
                    "sku": "SKU-REDIS",
                    "name": "Redis Juice",
                    "quantity": 1,
                    "unit_price": 12000,
                    "unit_weight_grams": 350.0,
                }
            ],
        },
        headers=device_headers_for_cabinet(cabinet),
    )
    snapshots = db_session.query(SessionCartSnapshot).filter(SessionCartSnapshot.session_id == UUID(session["id"])).all()

    assert response.status_code == 200
    assert len(snapshots) == 1


def test_live_cache_read_endpoint_requires_admin_and_returns_cache(
    monkeypatch,
    client,
    cabinet_factory,
    user_factory,
):
    cabinet = cabinet_factory(cabinet_code="CAB-REDIS-003")
    admin = user_factory(email="redis-admin@example.com", role=UserRole.ADMIN)
    customer = user_factory(email="redis-customer@example.com", role=UserRole.USER)

    monkeypatch.setattr(
        "app.services.live_cache_service.redis_get_json",
        lambda key: {"cabinet_id": str(cabinet.id), "is_online": True},
    )

    denied = client.get(
        f"/api/v1/live/devices/{cabinet.id}/hardware-status",
        headers=auth_headers_for(customer),
    )
    response = client.get(
        f"/api/v1/live/devices/{cabinet.id}/hardware-status",
        headers=auth_headers_for(admin),
    )

    assert denied.status_code == 403
    assert response.status_code == 200
    assert response.json()["cache_hit"] is True
    assert response.json()["data"]["is_online"] is True


def test_redis_health_endpoint_reports_unavailable_when_ping_fails(monkeypatch, client, user_factory):
    admin = user_factory(email="redis-health@example.com", role=UserRole.ADMIN)
    monkeypatch.setattr("app.services.live_cache_service.settings.REDIS_ENABLED", True)
    monkeypatch.setattr("app.services.live_cache_service.redis_ping", lambda: False)

    response = client.get("/api/v1/live/health/redis", headers=auth_headers_for(admin))

    assert response.status_code == 200
    assert response.json() == {"enabled": True, "healthy": False, "status": "unavailable"}
