from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from .backend_client import BackendClient
from .config import Settings
from .esp32_bridge import Esp32Bridge
from .models import DeviceEventType, Direction, HardwareStatus, SessionContext, UartMessage, WeightDetection
from .product_catalog import ProductCatalog
from .stable_weight import StableWeightEngine
from .telemetry_service import TelemetryService
from .temp_cart import TempCart
from .uart_parser import parse_uart_line
from .utils import utc_now
from .vision import VisionResult, VisionService, box_to_frame, diff_counts
from .vision_cart import ReconcileOutcome, VisionCartReconciler


logger = logging.getLogger(__name__)

# Seconds to wait before retrying a step of the finalize flow.
EMPTY_CART_RECHECK_SECONDS = 10.0
CART_READY_RETRY_SECONDS = 5.0
FINALIZE_RETRY_SECONDS = 5.0


@dataclass
class _VisionCart:
    """Per-session state for building the cart from camera counts."""

    started_at: float
    baseline_counts: dict[str, int] | None = None
    last_frame_index: int = -1
    door_closed_at: float | None = None
    final_reading_seen: bool = False
    rejections: int = 0
    last_outcome_key: tuple | None = None
    taken: dict[str, int] = field(default_factory=dict)
    last_status: str = "waiting_for_baseline"
    last_detail: str | None = None
    # Latest accepted reading of the closed, settled shelf; becomes the next session's baseline.
    final_counts: dict[str, int] | None = None
    final_weight_g: float | None = None


@dataclass(frozen=True)
class _ShelfMemory:
    """Shelf contents at the end of the previous session, and what the shelf weighed then."""

    counts: dict[str, int]
    weight_g: float


class SessionController:
    """Owns the single active shopping session and reacts to ESP32 messages.

    Flow: QR -> backend session -> UNLOCK -> door/weight events update the temp cart ->
    door closed -> cart_ready event -> finalize-cart -> session cleared.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        bridge: Esp32Bridge,
        backend: BackendClient,
        catalog: ProductCatalog,
        telemetry: TelemetryService | None = None,
        vision: VisionService | None = None,
    ) -> None:
        self._settings = settings
        self._bridge = bridge
        self._backend = backend
        self._catalog = catalog
        self._telemetry = telemetry or TelemetryService(settings, backend)
        self._vision = vision
        self._vision_off_at: float | None = None
        self._vision_cart: _VisionCart | None = None
        self._shelf_memory: _ShelfMemory | None = None
        self._reconciler = VisionCartReconciler(
            catalog,
            weight_check=settings.vision_weight_check,
            weight_slack_g=settings.vision_weight_slack_g,
        )
        self._session_start_weight_g: float | None = None
        self._weight_stable_since: float | None = None
        self._cart = TempCart()
        self._session: SessionContext | None = None
        self._weight_engine = StableWeightEngine(settings, catalog)
        self._hardware = HardwareStatus(
            cabinet_code=settings.cabinet_code,
            cabinet_id=settings.cabinet_id,
            device_code=settings.device_code,
        )
        self._online_event_sent = False
        self._offline_event_sent = False
        self._last_device_seen_monotonic = 0.0
        self._last_ping_sent_monotonic = 0.0
        self._message_handlers = {
            "ready": lambda message: self._hardware.mark_event("esp32_ready"),
            "weight": lambda message: self._handle_weight(message.value),
            "door": lambda message: self._handle_door(message.text or ""),
            "lock": lambda message: self._handle_lock(message.text or ""),
            "relay": lambda message: self._handle_relay(message.text or "unknown"),
            "status": lambda message: self._apply_status_payload(message.payload),
            "error": lambda message: self._handle_error(message.text),
        }

    @property
    def hardware_status(self) -> HardwareStatus:
        return self._hardware

    @property
    def session(self) -> SessionContext | None:
        return self._session

    # --- Public commands -------------------------------------------------

    def bootstrap(self) -> None:
        self._hardware.cabinet_id = self._backend.resolve_cabinet_id() or self._hardware.cabinet_id
        self._cancel_orphaned_sessions()
        connected = self._bridge.connect()
        self._hardware.is_online = connected
        self._hardware.touch()
        if connected:
            self._last_device_seen_monotonic = time.monotonic()
            self._emit_online_event_once()
            self.request_status()
        self._push_telemetry(force_status=True)

    def start_session_from_qr(self, qr_token: str) -> bool:
        if self._session:
            logger.warning("Ignoring QR token because a session is already active")
            return False

        session = self._backend.create_session_from_qr(qr_token)
        if not session:
            logger.warning("Failed to create session from QR token")
            return False

        self._session = session
        self._hardware.active_session_id = session.session_id
        self._hardware.cabinet_id = session.cabinet_id
        self._cart.clear()
        self._weight_engine.reset(
            initial_baseline_g=self._hardware.stable_weight_g or self._hardware.current_weight_g
        )
        self._session_start_weight_g = self._hardware.stable_weight_g or self._hardware.current_weight_g
        # With vision, the camera decides what is in the cart. Start it before the door opens
        # so the "before" view of the shelf is captured.
        self._vision_cart = _VisionCart(started_at=time.monotonic()) if self._vision else None
        self._carry_over_baseline()
        self._set_vision_active(True)

        if self._bridge.send_command("UNLOCK"):
            self._hardware.lock_state = "unlocking"
            self._send_device_event(DeviceEventType.UNLOCK_SENT, session.session_id, {"qr_token": qr_token})
        else:
            self._hardware.lock_state = "failed"
            self._send_device_event(
                DeviceEventType.UNLOCK_FAILED, session.session_id, {"reason": "serial_unavailable"}
            )

        self._hardware.mark_event("session_started")
        self._push_telemetry(force_status=True, force_cart=True)
        logger.info("Session started | session_id=%s", session.session_id)
        return True

    def request_status(self) -> bool:
        return self._bridge.send_command("STATUS")

    def request_ping(self) -> bool:
        return self._bridge.send_command("PING")

    def request_unlock(self) -> bool:
        if not self._session:
            logger.warning("No active session for manual unlock")
            return False
        return self._bridge.send_command("UNLOCK")

    def poll_once(self, timeout: float = 0.02) -> int:
        """Handle every UART line received since the last poll, then run periodic work.

        Waits at most `timeout` for data, so an idle loop still services heartbeat,
        finalize and telemetry. Returns the number of lines handled.
        """
        raw_lines = self._bridge.read_lines(timeout=timeout)
        for raw_line in raw_lines:
            message = parse_uart_line(raw_line)
            if message:
                self._handle_uart_message(message)

        self._handle_heartbeat()
        self._maybe_update_cart_from_vision()
        self._maybe_stop_vision()
        self._maybe_finalize_session()
        self._push_telemetry()
        return len(raw_lines)

    def force_finalize(self) -> None:
        current = self._session
        if not current:
            logger.warning("No active session to finalize")
            return
        if current.door_closed_at is None:
            current.door_closed_at = utc_now()
        current.next_finalize_attempt_at = 0.0
        self._maybe_finalize_session(force=True)

    # --- UART message handling -------------------------------------------

    def _handle_uart_message(self, message: UartMessage) -> None:
        self._hardware.is_online = True
        self._hardware.touch()
        self._last_device_seen_monotonic = time.monotonic()
        self._offline_event_sent = False
        self._emit_online_event_once()

        if self._session:
            self._session.touch()

        handler = self._message_handlers.get(message.kind)
        if handler:
            handler(message)

    def _handle_weight(self, weight_g: float | None) -> None:
        if weight_g is None:
            return

        self._hardware.current_weight_g = round(weight_g, 2)
        detection = self._weight_engine.process_weight(weight_g, self._cart)
        self._hardware.stable_weight_g = self._weight_engine.current_stable_weight_g
        self._hardware.baseline_weight_g = self._weight_engine.baseline_weight_g
        self._hardware.is_weight_stable = self._weight_engine.is_weight_stable
        if not self._hardware.is_weight_stable:
            self._weight_stable_since = None
        elif self._weight_stable_since is None:
            self._weight_stable_since = time.monotonic()

        if detection:
            self._apply_weight_detection(detection)

    def _handle_door(self, state: str) -> None:
        self._hardware.door_state = state
        self._hardware.mark_event(f"door_{state}")

        current = self._session
        if not current:
            return

        if state == "open":
            if self._vision_cart:
                self._vision_cart.final_counts = None  # the shelf can change again
            if current.door_opened_at is None:
                current.door_opened_at = utc_now()
                self._send_device_event(DeviceEventType.DOOR_OPENED, current.session_id)

        if state == "closed":
            current.door_closed_at = utc_now()
            if self._vision_cart:
                self._vision_cart.door_closed_at = time.monotonic()
                self._vision_cart.final_reading_seen = False
            self._schedule_vision_stop()
            self._send_device_event(DeviceEventType.DOOR_CLOSED, current.session_id)

    def _handle_lock(self, state: str) -> None:
        normalized = "unlocked" if state == "opened" else state
        self._hardware.lock_state = normalized
        self._hardware.mark_event(f"lock_{normalized}")

        if self._session and normalized == "failed":
            self._send_device_event(
                DeviceEventType.UNLOCK_FAILED, self._session.session_id, {"reason": "lock_failed"}
            )

    def _handle_relay(self, state: str) -> None:
        self._hardware.relay_state = state.lower()
        self._hardware.mark_event(f"relay_{self._hardware.relay_state}")

    def _handle_error(self, text: str | None) -> None:
        self._hardware.sync_state = "failed"
        self._hardware.sync_message = text
        self._hardware.mark_event("hardware_error")
        logger.warning("ESP32 error: %s", text)

    def _apply_status_payload(self, payload: dict[str, str]) -> None:
        if "door" in payload:
            self._hardware.door_state = payload["door"].lower()
        if "lock" in payload:
            self._hardware.lock_state = payload["lock"].lower()
        if "relay" in payload:
            self._hardware.relay_state = payload["relay"].lower()
        if "weight" in payload:
            try:
                self._hardware.current_weight_g = float(payload["weight"])
            except ValueError:
                logger.warning("Invalid weight in STATUS payload: %s", payload["weight"])
        self._hardware.mark_event("status_sync")

    def _apply_weight_detection(self, detection: WeightDetection) -> None:
        logger.info("Weight detection | %s | vision=%s", detection.to_dict(), self._vision_summary())

        if self._vision_cart:
            # The camera owns the cart this session; weight events only gate and verify it.
            self._hardware.mark_event(f"weight_{detection.direction}")
            self._push_telemetry(force_weight=True)
            return

        if not detection.is_actionable:
            self._cart.increment_uncertain()
            self._hardware.mark_event("uncertain_weight_delta")
            self._push_telemetry(force_weight=True)
            return

        product = self._catalog.get_by_sku(detection.sku)
        if not product:
            self._cart.increment_uncertain()
            return

        if detection.direction == Direction.PICKUP:
            self._cart.add_item(product, detection.quantity)
            detection.applied = True
        elif detection.direction == Direction.PUT_BACK:
            detection.applied = self._cart.remove_item(product.sku, detection.quantity)

        self._hardware.mark_event(f"temp_cart_{detection.direction}")
        self._push_telemetry(force_weight=True, force_cart=True)

    # --- Finalize / heartbeat --------------------------------------------

    def _maybe_finalize_session(self, force: bool = False) -> None:
        current = self._session
        if not current or current.door_closed_at is None:
            return

        now = time.monotonic()
        if not force:
            if current.finalize_started or now < current.next_finalize_attempt_at:
                return
            closed_age = utc_now() - current.door_closed_at
            if closed_age.total_seconds() < self._settings.session_finalize_delay_seconds:
                return
            if self._waiting_for_final_vision_reading(now):
                return

        if self._cart.is_empty():
            removed = self._removed_weight_g()
            if removed is not None and removed >= self._settings.min_significant_delta_g:
                # The cart is empty but the shelf is lighter: items left and could not be identified
                # (e.g. every camera reading was rejected). Do not give them away; leave it for review.
                logger.warning(
                    "Cart is empty but the shelf lost %.0f g; leaving session open for review | session=%s",
                    removed,
                    current.session_id,
                )
                self._hardware.mark_event("session_needs_review")
                current.next_finalize_attempt_at = now + EMPTY_CART_RECHECK_SECONDS
                return
            # Nothing taken: close the session instead of creating an empty order.
            if self._backend.cancel_session(current.session_id, "empty_cart"):
                logger.info("Session closed with nothing taken; cancelled | session=%s", current.session_id)
                self._hardware.mark_event("session_cancelled_empty")
                self._end_session_locally()
            else:
                logger.warning("Could not cancel empty session, will retry | session=%s", current.session_id)
                current.next_finalize_attempt_at = now + EMPTY_CART_RECHECK_SECONDS
            return

        if not current.cart_ready_sent:
            current.cart_ready_sent = self._send_device_event(
                DeviceEventType.CART_READY,
                current.session_id,
                {"item_count": self._cart.total_quantity, "subtotal": self._cart.subtotal},
            )
            if not current.cart_ready_sent:
                current.next_finalize_attempt_at = now + CART_READY_RETRY_SECONDS
                return

        current.mark_finalize_started()
        payload = self._cart.to_finalize_payload(
            source="raspberry_pi_gateway",
            confidence=self._settings.default_confidence,
            note=self._finalize_note(),
        )
        response = self._backend.finalize_cart(
            session_id=current.session_id,
            payload=payload,
            idempotency_key=f"finalize-{current.session_id}",
        )
        if response:
            logger.info("Cart finalized successfully | session=%s", current.session_id)
            self._hardware.mark_event("cart_finalized")
            self._end_session_locally()
            return

        logger.warning("Cart finalization failed | session=%s", current.session_id)
        current.schedule_finalize_retry(now + FINALIZE_RETRY_SECONDS)

    def _handle_heartbeat(self) -> None:
        now = time.monotonic()

        if self._hardware.is_online and self._last_device_seen_monotonic:
            age = now - self._last_device_seen_monotonic
            if age >= self._settings.heartbeat_interval_seconds * 2 and not self._offline_event_sent:
                self._hardware.is_online = False
                self._hardware.mark_event("device_offline")
                self._send_device_event(DeviceEventType.DEVICE_OFFLINE, None, {"reason": "heartbeat_timeout"})
                self._offline_event_sent = True
                self._online_event_sent = False

        if now - self._last_ping_sent_monotonic >= self._settings.heartbeat_interval_seconds:
            self.request_ping()
            self._last_ping_sent_monotonic = now

    def _end_session_locally(self) -> None:
        self._cart.clear()
        self._hardware.active_session_id = None
        self._weight_engine.reset(initial_baseline_g=self._hardware.stable_weight_g)
        self._session = None
        self._remember_shelf()
        self._vision_cart = None
        self._session_start_weight_g = None
        self._schedule_vision_stop()
        self._push_telemetry(force_status=True, force_cart=True)

    def _cancel_orphaned_sessions(self) -> None:
        """Sessions the backend still has open on this cabinet were lost when the gateway stopped
        (the cart lives in memory), and they block the customer and the cabinet. Close them."""
        for orphan in self._backend.list_open_sessions():
            session_id = str(orphan.get("id"))
            if self._session and self._session.session_id == session_id:
                continue
            if self._backend.cancel_session(session_id, "gateway_restarted"):
                logger.warning(
                    "Cancelled session left open by a previous gateway run | session=%s status=%s",
                    session_id,
                    orphan.get("status"),
                )

    # --- Vision ----------------------------------------------------------

    def _set_vision_active(self, active: bool) -> None:
        if self._vision:
            self._vision.set_active(active)
            self._vision_off_at = None

    def _schedule_vision_stop(self) -> None:
        if self._vision and self._vision.is_active and self._vision_off_at is None:
            linger = max(self._settings.vision_linger_seconds, self._settings.vision_final_wait_seconds)
            self._vision_off_at = time.monotonic() + linger

    def _maybe_stop_vision(self) -> None:
        if self._vision_off_at is None or time.monotonic() < self._vision_off_at:
            return
        # A door re-opened within the linger window keeps the camera running.
        if self._session and self._hardware.door_state == "open":
            self._vision_off_at = None
            return
        self._set_vision_active(False)

    def _carry_over_baseline(self) -> None:
        """Start from the shelf as the previous session left it, if nothing has changed since.

        That reading was taken with the door closed and nobody touching the shelf, whereas a live
        baseline races the customer: if the door opens and a hand is in before the camera has a
        settled view, there is no baseline until the shelf is back to its starting weight.
        """
        memory, state = self._shelf_memory, self._vision_cart
        start_weight = self._session_start_weight_g
        if not memory or not state or start_weight is None:
            return
        drift = abs(start_weight - memory.weight_g)
        if drift >= self._settings.min_significant_delta_g:
            logger.info("Shelf weight changed by %.0f g since the last session; not reusing its view", drift)
            return
        state.baseline_counts = dict(memory.counts)
        state.last_status = "baseline_carried_over"
        logger.info("Vision baseline carried over from the previous session | %s", state.baseline_counts)

    def _remember_shelf(self) -> None:
        state = self._vision_cart
        if not self._vision:
            return
        if state and state.final_counts is not None and state.final_weight_g is not None:
            self._shelf_memory = _ShelfMemory(dict(state.final_counts), state.final_weight_g)
        else:
            self._shelf_memory = None  # the shelf's contents are no longer known

    def _vision_counts(self) -> dict[str, int] | None:
        result = self._vision.latest() if self._vision else None
        return dict(result.counts) if result else None

    def _removed_weight_g(self) -> float | None:
        if self._session_start_weight_g is None or self._hardware.stable_weight_g is None:
            return None
        return round(self._session_start_weight_g - self._hardware.stable_weight_g, 2)

    def _is_settled(self, result: VisionResult, state: _VisionCart) -> bool:
        """True when every frame behind the smoothed counts was captured after the shelf settled.

        While a hand is in the cabinet, bottles are occluded and counts are unreliable; a stable
        load cell means nobody is touching the shelf. Without any load-cell data, trust the camera.
        """
        if result.window_started_at < state.started_at:
            return False  # frames from before this session
        if self._hardware.current_weight_g is None:
            return True
        return self._weight_stable_since is not None and result.window_started_at >= self._weight_stable_since

    def _maybe_update_cart_from_vision(self) -> None:
        state = self._vision_cart
        result = self._vision.latest() if (self._vision and state) else None
        if not state or result is None or result.frame_index == state.last_frame_index:
            return
        state.last_frame_index = result.frame_index
        if not self._is_settled(result, state):
            return

        if state.door_closed_at is not None and result.window_started_at >= state.door_closed_at:
            state.final_reading_seen = True

        removed_weight = self._removed_weight_g()
        if state.baseline_counts is None:
            # The "before" view: settled, and the shelf has not lost weight yet.
            if removed_weight is None or abs(removed_weight) < self._settings.min_significant_delta_g:
                state.baseline_counts = dict(result.counts)
                state.last_status = "baseline_set"
                state.last_detail = None
                logger.info("Vision baseline | %s", state.baseline_counts)
            else:
                state.last_detail = f"shelf already {removed_weight:g} g lighter than at session start"
            return

        outcome = self._reconciler.reconcile(state.baseline_counts, result.counts, removed_weight_g=removed_weight)
        self._apply_vision_outcome(state, outcome, result)
        if (
            state.door_closed_at is not None
            and result.window_started_at >= state.door_closed_at
            and self._hardware.door_state == "closed"
        ):
            accepted = outcome.applied and self._hardware.stable_weight_g is not None
            state.final_counts = dict(result.counts) if accepted else None
            state.final_weight_g = self._hardware.stable_weight_g if accepted else None

    def _apply_vision_outcome(self, state: _VisionCart, outcome: ReconcileOutcome, result: VisionResult) -> None:
        key = (outcome.status, tuple(sorted(result.counts.items())))
        repeated = key == state.last_outcome_key
        state.last_outcome_key = key
        state.last_status = outcome.status
        state.last_detail = None
        if outcome.expected_removed_g is not None and outcome.actual_removed_g is not None:
            state.last_detail = (
                f"camera {outcome.expected_removed_g:g} g vs scale {outcome.actual_removed_g:g} g "
                f"(allowed ±{outcome.allowed_error_g:g} g)"
            )

        if not outcome.applied:
            if not repeated:
                state.rejections += 1
                self._cart.increment_uncertain()
                self._hardware.mark_event(f"vision_{outcome.status}")
                logger.warning(
                    "Vision reading rejected | %s | counts=%s | expected_removed=%sg actual_removed=%sg allowed=%sg",
                    outcome.status,
                    result.counts,
                    outcome.expected_removed_g,
                    outcome.actual_removed_g,
                    outcome.allowed_error_g,
                )
            return

        if (outcome.unknown_labels or outcome.appeared) and not repeated:
            logger.warning(
                "Vision reading has items the cart cannot bill | unknown=%s appeared=%s",
                outcome.unknown_labels,
                outcome.appeared,
            )
            self._cart.increment_uncertain()

        state.taken = dict(outcome.quantities)
        if self._cart.set_quantities(self._reconciler.products_for(outcome.quantities)):
            self._hardware.mark_event("temp_cart_vision")
            self._push_telemetry(force_cart=True)

    def _waiting_for_final_vision_reading(self, now: float) -> bool:
        """After the door closes, give the camera a moment to report the final shelf state."""
        state = self._vision_cart
        if not state or state.door_closed_at is None or state.final_reading_seen:
            return False
        return now < state.door_closed_at + self._settings.vision_final_wait_seconds

    def _vision_summary(self) -> dict[str, object] | None:
        counts = self._vision_counts()
        if counts is None:
            return None
        summary: dict[str, object] = {"counts": counts}
        if self._vision_cart and self._vision_cart.baseline_counts is not None:
            summary["removed"] = diff_counts(self._vision_cart.baseline_counts, counts)
        return summary

    def _finalize_note(self) -> str:
        note = f"uncertain_events={self._cart.uncertain_events}"
        if self._vision_cart:
            taken = ",".join(f"{sku}:{qty}" for sku, qty in sorted(self._vision_cart.taken.items()))
            note += f";cart_source=vision;vision_taken={taken or 'none'};vision_rejections={self._vision_cart.rejections}"
        return note

    # --- Status ----------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """JSON-ready view of the gateway for status pages. Call from the main loop thread."""
        hardware = self._hardware
        session = self._session
        return {
            "hardware": {
                "cabinet_code": hardware.cabinet_code,
                "device_code": hardware.device_code,
                "is_online": hardware.is_online,
                "door_state": hardware.door_state,
                "lock_state": hardware.lock_state,
                "current_weight_g": hardware.current_weight_g,
                "stable_weight_g": hardware.stable_weight_g,
                "is_weight_stable": hardware.is_weight_stable,
                "latest_event": hardware.latest_event,
                "latest_event_at": hardware.latest_event_at.isoformat() if hardware.latest_event_at else None,
            },
            "session": None
            if session is None
            else {
                "session_id": session.session_id,
                "session_code": session.session_code,
                "door_opened_at": session.door_opened_at.isoformat() if session.door_opened_at else None,
                "door_closed_at": session.door_closed_at.isoformat() if session.door_closed_at else None,
                "cart_ready_sent": session.cart_ready_sent,
                "finalize_started": session.finalize_started,
                "finalize_attempts": session.finalize_attempts,
                "removed_weight_g": self._removed_weight_g(),
            },
            "cart": {
                "source": "vision" if self._vision_cart else "weight",
                "items": [
                    {
                        "sku": item.sku,
                        "name": item.name,
                        "quantity": item.quantity,
                        "unit_price": item.unit_price,
                        "subtotal": item.subtotal,
                    }
                    for item in self._cart.items()
                ],
                "total_quantity": self._cart.total_quantity,
                "subtotal": self._cart.subtotal,
                "uncertain_events": self._cart.uncertain_events,
            },
            "vision": self._vision_snapshot(),
        }

    def _vision_snapshot(self) -> dict[str, Any] | None:
        if not self._vision:
            return None
        info = self._vision.describe()
        latest = self._vision.latest()
        latest_view = None
        if latest is not None:
            latest_view = {
                "frame_index": latest.frame_index,
                "age_ms": round((time.monotonic() - latest.captured_at) * 1000),
                "frame_width": latest.frame_width,
                "frame_height": latest.frame_height,
                "counts": latest.counts,
                "timing_ms": {key: round(value, 1) for key, value in latest.timing_ms.items()},
                "detections": [
                    {
                        "label": detection.label,
                        "score": round(detection.score, 3),
                        "box": box_to_frame(
                            detection,
                            latest.frame_width,
                            latest.frame_height,
                            info["input_width"],
                            info["input_height"],
                            info["resize_mode"],
                        )
                        if latest.frame_width and info["input_width"] and info["resize_mode"]
                        else None,
                    }
                    for detection in latest.detections
                ],
            }
        state = self._vision_cart
        return {
            **info,
            "active": self._vision.is_active,
            "stats": self._vision.stats(),
            "latest": latest_view,
            "cart_state": None
            if state is None
            else {
                "baseline_counts": state.baseline_counts,
                "taken": state.taken,
                "rejections": state.rejections,
                "last_status": state.last_status,
                "last_detail": state.last_detail,
                "removed": diff_counts(state.baseline_counts, latest.counts)
                if state.baseline_counts is not None and latest is not None
                else None,
            },
        }

    # --- Backend helpers -------------------------------------------------

    def _emit_online_event_once(self) -> None:
        if self._online_event_sent:
            return
        self._online_event_sent = self._send_device_event(
            DeviceEventType.DEVICE_ONLINE, None, {"cabinet_code": self._settings.cabinet_code}
        )

    def _send_device_event(
        self,
        event_type: str,
        session_id: str | None,
        payload_json: dict[str, Any] | None = None,
    ) -> bool:
        return self._backend.send_device_event(
            event_type=event_type,
            session_id=session_id,
            payload_json=payload_json,
            correlation_id=f"{event_type}:{session_id or 'cabinet'}:{int(time.time() * 1000)}",
        )

    def _push_telemetry(self, **force: bool) -> None:
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self._session,
            cart=self._cart,
            **force,
        )
