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
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="backend-event-sync",
            daemon=True,
        )
        self._thread.start()

    def wake(self) -> None:
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread:
            self._thread.join(timeout=5.0)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            # A wake arriving during HTTP must remain set for the next drain.
            self._wake_event.clear()
            try:
                self._backend.sync_pending_queue()
            except Exception:
                logger.exception("BACKEND_SYNC worker iteration failed")
            self._wake_event.wait(self._interval_seconds)
