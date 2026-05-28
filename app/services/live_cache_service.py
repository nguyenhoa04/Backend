from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder

from app.core.config import settings
from app.core.redis_client import redis_get_json, redis_ping, redis_set_json


class LiveCacheService:
    def __init__(self, *, key_prefix: str | None = None, ttl_seconds: int | None = None) -> None:
        self.key_prefix = key_prefix or settings.REDIS_KEY_PREFIX
        self.ttl_seconds = ttl_seconds or settings.LIVE_CACHE_TTL_SECONDS

    def set_latest_hardware_status(self, device_id: UUID | str, payload: Any) -> bool:
        return self._set(self._device_key(device_id, "hardware_status"), payload)

    def get_latest_hardware_status(self, device_id: UUID | str) -> dict[str, Any] | None:
        return self._get(self._device_key(device_id, "hardware_status"))

    def set_latest_weight(self, device_id: UUID | str, payload: Any, *, shelf_id: str | None = None) -> bool:
        return self._set(self._weight_key(device_id, shelf_id=shelf_id), payload)

    def get_latest_weight(self, device_id: UUID | str, *, shelf_id: str | None = None) -> dict[str, Any] | None:
        return self._get(self._weight_key(device_id, shelf_id=shelf_id))

    def set_latest_temp_cart(self, session_id: UUID | str, payload: Any) -> bool:
        return self._set(self._session_key(session_id, "temp_cart:latest"), payload)

    def get_latest_temp_cart(self, session_id: UUID | str) -> dict[str, Any] | None:
        return self._get(self._session_key(session_id, "temp_cart:latest"))

    def set_active_session(self, cabinet_id: UUID | str, session_id: UUID | str, payload: Any) -> bool:
        session_saved = self._set(self._session_key(session_id, "state"), payload)
        cabinet_saved = self._set(self._cabinet_key(cabinet_id, "active_session"), payload)
        return session_saved and cabinet_saved

    def set_device_heartbeat(self, device_id: UUID | str, payload: Any) -> bool:
        return self._set(self._device_key(device_id, "heartbeat"), payload)

    def get_device_heartbeat(self, device_id: UUID | str) -> dict[str, Any] | None:
        return self._get(self._device_key(device_id, "heartbeat"))

    def health(self) -> dict[str, Any]:
        enabled = settings.REDIS_ENABLED
        healthy = redis_ping() if enabled else False
        return {
            "enabled": enabled,
            "healthy": healthy,
            "status": "healthy" if healthy else ("disabled" if not enabled else "unavailable"),
        }

    def _set(self, key: str, payload: Any) -> bool:
        encoded = jsonable_encoder(payload)
        if not isinstance(encoded, dict):
            encoded = {"value": encoded}
        return redis_set_json(key, encoded, ttl_seconds=self.ttl_seconds)

    @staticmethod
    def _get(key: str) -> dict[str, Any] | None:
        return redis_get_json(key)

    def _device_key(self, device_id: UUID | str, suffix: str) -> str:
        return f"{self.key_prefix}:device:{device_id}:{suffix}"

    def _cabinet_key(self, cabinet_id: UUID | str, suffix: str) -> str:
        return f"{self.key_prefix}:cabinet:{cabinet_id}:{suffix}"

    def _weight_key(self, device_id: UUID | str, *, shelf_id: str | None) -> str:
        if shelf_id:
            return f"{self.key_prefix}:device:{device_id}:shelf:{shelf_id}:weight:latest"
        return f"{self.key_prefix}:device:{device_id}:weight:latest"

    def _session_key(self, session_id: UUID | str, suffix: str) -> str:
        return f"{self.key_prefix}:session:{session_id}:{suffix}"
