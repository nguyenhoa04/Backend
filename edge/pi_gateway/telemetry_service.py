from __future__ import annotations

import logging
import time
from typing import Callable

from backend_client import BackendClient
from config import Settings
from models import HardwareStatus, SessionContext
from temp_cart import TempCart
from utils import payload_fingerprint


logger = logging.getLogger(__name__)


class TelemetryService:
    def __init__(self, settings: Settings, backend: BackendClient, *, cart_ready: Callable[[], bool] | None = None) -> None:
        self._settings = settings
        self._backend = backend
        self._cart_ready = cart_ready
        self._last_status_push_at = 0.0
        self._last_weight_push_at = 0.0
        self._last_cart_push_at = 0.0
        self._last_status_hash: str | None = None
        self._last_weight_hash: str | None = None
        self._last_cart_hash: str | None = None
        self._last_cart_state_hash: str | None = None
        self._cart_snapshot_sequence = 0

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
        self._maybe_push_hardware_status(hardware_status, force=force_status)
        self._maybe_push_weight(hardware_status, force=force_weight)
        if session and (self._cart_ready is None or self._cart_ready()):
            self._maybe_push_cart(session.session_id, cart, force=force_cart)

    def _maybe_push_hardware_status(self, hardware_status: HardwareStatus, *, force: bool) -> None:
        payload = hardware_status.to_hardware_status_payload()
        fingerprint = payload_fingerprint({key: value for key, value in payload.items() if key != "device_timestamp"})
        now = time.monotonic()
        due = now - self._last_status_push_at >= self._settings.hardware_status_interval_seconds

        if force or due or fingerprint != self._last_status_hash:
            if self._backend.send_hardware_status(hardware_status):
                self._last_status_push_at = now
                self._last_status_hash = fingerprint

    def _maybe_push_weight(self, hardware_status: HardwareStatus, *, force: bool) -> None:
        if hardware_status.current_weight_g is None:
            return

        payload = hardware_status.to_weight_payload()
        fingerprint = payload_fingerprint({key: value for key, value in payload.items() if key != "device_timestamp"})
        now = time.monotonic()
        due = now - self._last_weight_push_at >= self._settings.weight_telemetry_interval_seconds

        if force or due or fingerprint != self._last_weight_hash:
            if self._backend.send_weight_telemetry(hardware_status):
                self._last_weight_push_at = now
                self._last_weight_hash = fingerprint

    def _maybe_push_cart(self, session_id: str, cart: TempCart, *, force: bool) -> None:
        cart_state = {
            "items": cart.snapshot(),
            "total_quantity": cart.total_quantity,
            "subtotal": cart.subtotal,
            "uncertain_events": cart.uncertain_events,
        }
        cart_state_hash = payload_fingerprint(cart_state)
        if cart_state_hash != self._last_cart_state_hash:
            self._cart_snapshot_sequence += 1
            self._last_cart_state_hash = cart_state_hash

        payload = cart.to_temp_cart_payload(
            session_id=session_id,
            snapshot_version=(
                f"{session_id}:{self._cart_snapshot_sequence}:"
                f"{cart.total_quantity}:{cart.subtotal}:{cart.uncertain_events}"
            ),
        )
        fingerprint = payload_fingerprint(payload)
        now = time.monotonic()
        due = now - self._last_cart_push_at >= self._settings.temp_cart_push_interval_seconds

        if force or due or fingerprint != self._last_cart_hash:
            if self._backend.send_temp_cart_snapshot(session_id=session_id, payload=payload):
                self._last_cart_push_at = now
                self._last_cart_hash = fingerprint
                logger.info(
                    "TEMP_CART_SYNC_QUEUED session=%s snapshot=%s quantity=%d",
                    session_id, payload["snapshot_version"], cart.total_quantity,
                )
