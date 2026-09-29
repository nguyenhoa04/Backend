from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .config import Settings
from .models import SessionContext


logger = logging.getLogger(__name__)

DEVICE_TYPE = "raspberry_pi"
MISSING_ENDPOINT_RECHECK_SECONDS = 300.0
# Backend session states that still hold the cabinet (see backend SessionRepository).
ACTIVE_SESSION_STATUSES = frozenset({"created", "authorized", "unlocked", "shopping", "pending_checkout"})


class BackendClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.Client(
            base_url=f"{settings.backend_base_url.rstrip('/')}/api/v1",
            timeout=settings.http_timeout_seconds,
        )
        self._resolved_cabinet_id = settings.cabinet_id
        self._missing_endpoints: dict[str, float] = {}
        self._last_status_code: int | None = None

    def close(self) -> None:
        self._client.close()

    def create_session_from_qr(self, token: str) -> SessionContext | None:
        data = self._request(
            "POST",
            "/sessions/from-qr",
            json={
                "token": token,
                "cabinet_code": self._settings.cabinet_code,
            },
        )
        if not data:
            return None

        self._resolved_cabinet_id = data.get("cabinet_id") or self._resolved_cabinet_id
        return SessionContext(
            session_id=data["id"],
            session_code=data["session_code"],
            cabinet_id=data["cabinet_id"],
            cabinet_code=data.get("cabinet_code") or self._settings.cabinet_code,
            qr_token=token,
            status=data["status"],
        )

    def resolve_cabinet_id(self) -> str | None:
        if self._resolved_cabinet_id:
            return self._resolved_cabinet_id

        data = self._request("GET", "/cabinets", params={"offset": 0, "limit": 100}, include_device_auth=False)
        if not data:
            return None

        for item in data.get("items", []):
            if item.get("cabinet_code") == self._settings.cabinet_code or item.get("device_code") == self._settings.device_code:
                self._resolved_cabinet_id = item["id"]
                return self._resolved_cabinet_id
        return None

    def send_device_event(
        self,
        *,
        event_type: str,
        session_id: str | None,
        payload_json: dict[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> bool:
        cabinet_id = self.resolve_cabinet_id()
        if not cabinet_id:
            logger.warning("Cannot send device event without resolved cabinet_id")
            return False

        payload = {
            "cabinet_id": cabinet_id,
            "session_id": session_id,
            "device_type": DEVICE_TYPE,
            "device_code": self._settings.device_code,
            "event_type": event_type,
            "correlation_id": correlation_id,
            "payload_json": payload_json,
        }
        return self._request("POST", "/device-events", json=payload) is not None

    def send_hardware_status(self, payload: dict[str, Any]) -> bool:
        return self._post_telemetry("/device-telemetry/hardware-status", payload)

    def send_weight_telemetry(self, payload: dict[str, Any]) -> bool:
        return self._post_telemetry("/device-telemetry/weight", payload)

    def send_temp_cart_snapshot(self, payload: dict[str, Any]) -> bool:
        return self._post_telemetry("/device-telemetry/temp-cart", payload)

    def finalize_cart(
        self,
        *,
        session_id: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        return self._request(
            "POST",
            f"/sessions/{session_id}/finalize-cart",
            json=payload,
            headers={"Idempotency-Key": idempotency_key},
        )

    def cancel_session(self, session_id: str, reason: str) -> bool:
        """Close a session that will not be paid (empty cart, or lost on a gateway restart)."""
        return self._request("POST", f"/sessions/{session_id}/cancel", json={"reason": reason}) is not None

    def list_open_sessions(self) -> list[dict[str, Any]]:
        """Active sessions on this cabinet according to the backend (most recent first)."""
        cabinet_id = self.resolve_cabinet_id()
        if not cabinet_id:
            return []
        data = self._request("GET", "/sessions", params={"offset": 0, "limit": 100}, include_device_auth=False)
        return [
            item
            for item in (data or {}).get("items", [])
            if str(item.get("cabinet_id")) == str(cabinet_id) and item.get("status") in ACTIVE_SESSION_STATUSES
        ]

    def send_sync_result(
        self,
        *,
        status: str,
        message: str | None,
        baseline_weight_g: float | None = None,
        session_id: str | None = None,
        details_json: dict[str, Any] | None = None,
    ) -> bool:
        return self._post_telemetry(
            "/device-telemetry/sync-result",
            {
                "session_id": session_id,
                "operation_type": "weight_sync",
                "status": status,
                "message": message,
                "baseline_weight_g": baseline_weight_g,
                "details_json": details_json,
            },
        )

    def _post_telemetry(self, path: str, payload: dict[str, Any]) -> bool:
        # The backend does not expose /device-telemetry yet, so a 404 is expected and not an error.
        # Remember it for a while instead of paying a round trip on every push.
        retry_at = self._missing_endpoints.get(path)
        if retry_at is not None and time.monotonic() < retry_at:
            return False
        data = self._request("POST", path, json=payload, allow_404=True)
        if data is None and self._last_status_code == 404:
            self._missing_endpoints[path] = time.monotonic() + MISSING_ENDPOINT_RECHECK_SECONDS
            return False
        self._missing_endpoints.pop(path, None)
        return data is not None

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        include_device_auth: bool = True,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        request_headers = {}
        if include_device_auth:
            request_headers.update(self._device_headers())
        if headers:
            request_headers.update(headers)

        self._last_status_code = None
        for attempt in range(self._settings.http_retry_count + 1):
            try:
                response = self._client.request(
                    method=method,
                    url=path,
                    json=json,
                    params=params,
                    headers=request_headers,
                )
            except httpx.RequestError as exc:
                logger.warning(
                    "Backend request failed | %s %s | attempt=%d | error=%s",
                    method,
                    path,
                    attempt + 1,
                    exc,
                )
                if attempt < self._settings.http_retry_count:
                    time.sleep(self._settings.http_retry_delay_seconds)
                    continue
                return None

            self._last_status_code = response.status_code
            if allow_404 and response.status_code == 404:
                logger.info("Backend endpoint not available yet: %s %s", method, path)
                return None

            if response.is_success:
                return _safe_json(response)

            logger.warning(
                "Backend rejected request | %s %s | status=%d | body=%s",
                method,
                path,
                response.status_code,
                response.text[:300],
            )
            return None

        return None

    def _device_headers(self) -> dict[str, str]:
        return {
            "X-Device-Code": self._settings.device_code,
            "X-Device-Key": self._settings.device_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
