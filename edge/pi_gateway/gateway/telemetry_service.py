from __future__ import annotations

import logging
import threading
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

# Weight readings drift with sensor noise, so they never count as a "change" on their own.
# Real weight events force a push from the controller; otherwise weights ride the interval.
WEIGHT_FIELDS = frozenset(
    {"device_timestamp", "current_weight_g", "stable_weight_g", "baseline_weight_g", "is_weight_stable"}
)


@dataclass
class _Channel:
    """Throttle for one telemetry stream: push when forced, when the payload changed, or when the interval elapsed.

    A failed push also waits a full interval before retrying, so an unreachable or missing
    endpoint costs one request per interval instead of one per loop iteration.
    """

    interval_seconds: float
    ignored_fields: frozenset[str] = frozenset()
    push_on_change: bool = True
    last_attempt_at: float | None = None
    last_fingerprint: str | None = None
    last_ok: bool = True

    def should_push(self, fingerprint: str, *, force: bool, now: float) -> bool:
        if force or self.last_attempt_at is None:
            return True
        if now - self.last_attempt_at >= self.interval_seconds:
            return True
        # Changes go out immediately, unless the last attempt failed: then wait for the interval.
        return self.push_on_change and self.last_ok and fingerprint != self.last_fingerprint

    def fingerprint(self, payload: dict[str, Any]) -> str:
        return payload_fingerprint({k: v for k, v in payload.items() if k not in self.ignored_fields})

    def record(self, fingerprint: str, *, ok: bool, now: float) -> None:
        self.last_attempt_at = now
        self.last_ok = ok
        if ok:
            self.last_fingerprint = fingerprint


class _BackgroundSender:
    """Sends telemetry on a worker thread. Keeps only the newest pending payload per channel."""

    def __init__(self) -> None:
        self._pending: dict[str, Callable[[], bool]] = {}
        self._lock = threading.Lock()
        self._wakeup = threading.Event()
        self._thread = threading.Thread(target=self._run, name="telemetry-sender", daemon=True)
        self._thread.start()

    def submit(self, channel: str, send: Callable[[], bool]) -> None:
        with self._lock:
            self._pending[channel] = send
        self._wakeup.set()

    def _run(self) -> None:
        while True:
            self._wakeup.wait()
            self._wakeup.clear()
            with self._lock:
                batch, self._pending = self._pending, {}
            for send in batch.values():
                try:
                    send()
                except Exception:  # noqa: BLE001 - telemetry must never kill the worker
                    logger.exception("Telemetry push failed")


class TelemetryService:
    """Pushes hardware status, weight, and temp-cart snapshots to the backend, throttled per stream.

    With background=True the HTTP calls run on a worker thread so the UART/weight loop never
    waits on the network. Pass a BackendClient that is not shared with the main thread.
    """

    def __init__(self, settings: Settings, backend: BackendClient, *, background: bool = False) -> None:
        self._backend = backend
        self._status = _Channel(settings.hardware_status_interval_seconds, ignored_fields=WEIGHT_FIELDS)
        self._weight = _Channel(settings.weight_telemetry_interval_seconds, push_on_change=False)
        self._cart = _Channel(settings.temp_cart_push_interval_seconds)
        self._sender = _BackgroundSender() if background else None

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
        self._push(
            "status",
            self._status,
            hardware_status.to_hardware_status_payload(),
            self._backend.send_hardware_status,
            force=force_status,
        )

        if hardware_status.current_weight_g is not None:
            self._push(
                "weight",
                self._weight,
                hardware_status.to_weight_payload(),
                self._backend.send_weight_telemetry,
                force=force_weight,
            )

        if session:
            payload = cart.to_temp_cart_payload(
                session_id=session.session_id,
                snapshot_version=f"{session.session_id}:{cart.total_quantity}:{cart.subtotal}:{cart.uncertain_events}",
            )
            self._push("cart", self._cart, payload, self._backend.send_temp_cart_snapshot, force=force_cart)

    def _push(
        self,
        name: str,
        channel: _Channel,
        payload: dict[str, Any],
        send: Callable[[dict[str, Any]], bool],
        *,
        force: bool,
    ) -> None:
        fingerprint = channel.fingerprint(payload)
        now = time.monotonic()
        if not channel.should_push(fingerprint, force=force, now=now):
            return

        if self._sender is None:
            channel.record(fingerprint, ok=send(payload), now=now)
            return

        # Record optimistically; the worker only sends. Telemetry is best-effort and periodic.
        channel.record(fingerprint, ok=True, now=now)
        self._sender.submit(name, lambda: send(payload))
