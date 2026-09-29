from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .backend_client import BackendClient
from .config import Settings
from .models import HardwareStatus, SessionContext
from .temp_cart import TempCart
from .utils import payload_fingerprint


logger = logging.getLogger(__name__)


@dataclass
class _Channel:
    """Throttle for one telemetry stream: push when forced, when the payload changed, or when the interval elapsed."""

    interval_seconds: float
    last_push_at: float = 0.0
    last_fingerprint: str | None = None

    def push(self, payload: dict[str, Any], send: Callable[[], bool], *, force: bool) -> bool:
        fingerprint = payload_fingerprint(payload)
        now = time.monotonic()
        due = now - self.last_push_at >= self.interval_seconds
        if not (force or due or fingerprint != self.last_fingerprint):
            return False
        if not send():
            return False
        self.last_push_at = now
        self.last_fingerprint = fingerprint
        return True


class TelemetryService:
    def __init__(self, settings: Settings, backend: BackendClient) -> None:
        self._backend = backend
        self._status = _Channel(settings.hardware_status_interval_seconds)
        self._weight = _Channel(settings.weight_telemetry_interval_seconds)
        self._cart = _Channel(settings.temp_cart_push_interval_seconds)

    def push_if_needed(
        self,
        *,
        hardware_status: HardwareStatus,
        session: SessionContext | None,
        cart: TempCart,
        force_status: bool = False,
        force_weight: bool = False,
        force_cart: bool = False,
    ) -> None:
        self._status.push(
            hardware_status.to_hardware_status_payload(),
            lambda: self._backend.send_hardware_status(hardware_status),
            force=force_status,
        )

        if hardware_status.current_weight_g is not None:
            self._weight.push(
                hardware_status.to_weight_payload(),
                lambda: self._backend.send_weight_telemetry(hardware_status),
                force=force_weight,
            )

        if session:
            self._push_cart(session.session_id, cart, force=force_cart)

    def _push_cart(self, session_id: str, cart: TempCart, *, force: bool) -> None:
        payload = cart.to_temp_cart_payload(
            session_id=session_id,
            snapshot_version=f"{session_id}:{cart.total_quantity}:{cart.subtotal}:{cart.uncertain_events}",
        )
        if self._cart.push(payload, lambda: self._backend.send_temp_cart_snapshot(payload), force=force):
            logger.info("Temp cart snapshot pushed | session=%s | items=%d", session_id, cart.total_quantity)
