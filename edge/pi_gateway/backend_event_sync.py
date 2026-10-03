from __future__ import annotations

import logging
import threading

from backend_client import BackendClient


logger = logging.getLogger(__name__)


class BackendEventSync:
    """Moves slow/retrying HTTP work off camera, inference and UART loops."""

    def __init__(self, backend: BackendClient, *, interval_seconds: float = 0.25) -> None:
        self._backend = backend
        self._interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._telemetry_wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._telemetry_thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        if hasattr(self._backend, "recover_outbox"):
            self._backend.recover_outbox()
            self._backend.set_sync_waker(self.wake)
        self._thread = threading.Thread(
            target=self._run,
            name="backend-event-sync",
            daemon=True,
        )
        self._thread.start()
        if isinstance(self._backend, BackendClient):
            self._telemetry_thread = threading.Thread(target=self._run_telemetry, name="backend-telemetry-sync", daemon=True)
            self._telemetry_thread.start()

    def wake(self) -> None:
        self._wake_event.set()
        self._telemetry_wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        self._telemetry_wake_event.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        if self._telemetry_thread:
            self._telemetry_thread.join(timeout=5.0)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            # A wake arriving during HTTP must remain set for the next drain.
            self._wake_event.clear()
            try:
                if isinstance(self._backend, BackendClient):
                    self._backend.sync_pending_queue(lane="commerce")
                else:
                    self._backend.sync_pending_queue()
            except Exception:
                logger.exception("BACKEND_SYNC worker iteration failed")
            self._wake_event.wait(self._interval_seconds)

    def _run_telemetry(self) -> None:
        while not self._stop_event.is_set():
            self._telemetry_wake_event.clear()
            try:
                self._backend.sync_pending_queue(lane="telemetry")
            except Exception:
                logger.exception("TELEMETRY_SYNC worker iteration failed")
            self._telemetry_wake_event.wait(max(0.25, self._interval_seconds))
