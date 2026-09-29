"""
session_controller.py
---------------------
Orchestrates one complete vending session on the Raspberry Pi.

Lifecycle:
    1. start_session(session_id)  — when QR scan is approved by backend
    2. [WeightMonitor fires DeltaEvents automatically]
    3. end_session()              — when door close is detected
       → builds payload → POSTs to backend
    4. State is reset automatically after checkout

The controller is the only module that touches both TempCart and
DetectionEngine.  All other modules are unaware of each other.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from backend_client import BackendClient
from cart_logic import TempCart
from detection_engine import Confidence, DetectionEngine
from weight_monitor import DeltaEvent, WeightMonitor

logger = logging.getLogger(__name__)


class SessionController:
    """
    Central coordinator for one customer session.

    Thread safety:  DeltaEvent callbacks come from WeightMonitor's daemon thread.
    The cart mutation is protected by a simple Lock so the main thread can
    also safely call end_session() at any time.
    """

    def __init__(
        self,
        backend_url: str = "http://192.168.1.100:8000",
        serial_port: str = "/dev/ttyUSB0",
        demo_mode: bool = False,
    ) -> None:
        self.cart = TempCart()
        self.engine = DetectionEngine()
        self.backend = BackendClient(base_url=backend_url)
        self._demo_mode = demo_mode

        self._session_id: Optional[str] = None
        self._cart_lock = threading.Lock()
        self._monitor = WeightMonitor(
            on_delta=self._on_delta,
            port=serial_port,
        )

    # ── Session lifecycle ─────────────────────

    def start_session(self, session_id: str) -> None:
        """
        Call this when the backend confirms a QR scan is valid.

        Initialises cart, resets weight baseline, and starts monitoring.
        """
        with self._cart_lock:
            self._session_id = session_id
            self.cart.reset()

        self._monitor.reset_baseline()
        if not self._demo_mode:
            self._monitor.start()

        logger.info("SESSION START | id=%s", session_id)

    def end_session(self) -> bool:
        """
        Call this when the cabinet door-close sensor fires.

        Stops the monitor, builds the finalize-cart payload,
        POSTs it to the backend, then resets local state.

        Returns:
            True  — backend accepted the payload.
            False — network/server error (session_id is still reset to avoid double-charge).
        """
        if not self._session_id:
            logger.error("end_session() called with no active session")
            return False

        logger.info("SESSION END | waiting 3s for weight to settle…")
        time.sleep(3.0)   # let the spring/door settle before final read

        if not self._demo_mode:
            self._monitor.stop()

        with self._cart_lock:
            session_id = self._session_id
            payload = self.cart.to_payload(session_id)
            self.cart.print_receipt()

        logger.info("Sending finalize-cart to backend…")
        success = self.backend.finalize_cart(session_id, payload)

        # Always reset — do not retry automatically to avoid double charges
        self._reset()

        return success

    def cancel_session(self) -> None:
        """
        Abort session without sending anything to the backend.
        Use when the door never opened or QR was revoked.
        """
        logger.info("SESSION CANCELLED | %s", self._session_id)
        if not self._demo_mode:
            self._monitor.stop()
        self._reset()

    # ── Delta handler (WeightMonitor callback) ────────────────────────

    def _on_delta(self, event: DeltaEvent) -> None:
        """Called from WeightMonitor's background thread."""
        with self._cart_lock:
            if not self._session_id:
                logger.debug("DeltaEvent outside session — ignored")
                return

            snapshot = self.cart.items_snapshot()

        result = self.engine.process(event, snapshot)
        logger.info("Detection: %s", result)

        with self._cart_lock:
            if not result.is_actionable:
                logger.info("UNCERTAIN detection — cart unchanged")
                self.cart.increment_uncertain()
                return

            if result.direction == "PICKUP":
                self.cart.add(result.product, result.quantity)
            elif result.direction == "PUTBACK":
                ok = self.cart.remove(result.product.sku, result.quantity)
                if not ok:
                    # remove() already logged the warning
                    self.cart.increment_uncertain()

            if result.confidence == Confidence.LOW:
                logger.warning(
                    "LOW-confidence detection applied | %s ×%d | Δ=%.1f g",
                    result.product.name, result.quantity, result.abs_delta,
                )

    # ── Internal helpers ──────────────────────

    def _reset(self) -> None:
        with self._cart_lock:
            self._session_id = None
            self.cart.reset()

    @property
    def is_active(self) -> bool:
        return self._session_id is not None

    # ── Demo injection (no hardware) ──────────

    def inject_weight(self, grams: float) -> None:
        """
        Push a synthetic reading into the weight monitor.
        Only available when demo_mode=True.
        """
        if not self._demo_mode:
            raise RuntimeError("inject_weight() only available in demo_mode")
        self._monitor.inject_reading(grams)

    def inject_event(self, event: DeltaEvent) -> None:
        """Directly fire a DeltaEvent — skips WeightMonitor entirely."""
        self._on_delta(event)
