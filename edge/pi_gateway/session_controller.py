from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from backend_client import BackendClient
from admin_session_reset import AdminSessionResetMixin
from checkout import CheckoutCoordinator
from pathlib import Path
from config import Settings
from edge_event_processor import EdgeEventProcessor
from esp32_bridge import Esp32Bridge
from final_reconciliation import FinalInventoryReconciler
from models import HardwareStatus, SessionContext, UartMessage, WeightReading
from product_catalog import ProductCatalog
from session_context import SessionContextStore
from shelf_vision import ShelfVisionCoordinator
from shelf_config import normalize_shelf_id
from telemetry_service import TelemetryService
from temp_cart import TempCart
from uart_parser import parse_uart_line
from utils import utc_now
from vision_runner import VisionCandidateStore
from weight_event_detector import WeightEventDetector


logger = logging.getLogger(__name__)


@dataclass
class _BaselineWeightPrime:
    started_at_monotonic: float
    next_request_at_monotonic: float
    attempts: int = 0
    fresh_samples: dict[str, int] = field(default_factory=dict)
    ready_shelves: set[str] = field(default_factory=set)
    ready_at_monotonic: float | None = None
    timed_out: bool = False


class SessionController(AdminSessionResetMixin):
    def __init__(
        self,
        *,
        settings: Settings,
        bridge: Esp32Bridge,
        backend: BackendClient,
        catalog: ProductCatalog,
        edge_event_processor: EdgeEventProcessor | None = None,
        weight_event_detector: WeightEventDetector | None = None,
        vision_candidate_store: VisionCandidateStore | None = None,
        shelf_vision: ShelfVisionCoordinator | None = None,
        final_reconciler: FinalInventoryReconciler | None = None,
        wake_backend_sync: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._bridge = bridge
        self._backend = backend
        self._catalog = catalog
        self._edge_event_processor = edge_event_processor
        self._weight_event_detector = weight_event_detector
        self._vision_candidate_store = vision_candidate_store
        self._shelf_vision = shelf_vision
        self._final_reconciler = final_reconciler
        self._wake_backend_sync = wake_backend_sync
        self._telemetry = TelemetryService(
            settings, backend,
            cart_ready=lambda: self._edge_event_processor is None or self._edge_event_processor.prepare_cart_delivery(),
        )
        self._cart = TempCart()
        self._sessions = SessionContextStore()
        self._hardware = HardwareStatus(
            cabinet_code=settings.cabinet_code,
            cabinet_id=settings.cabinet_id,
            device_code=settings.device_code,
        )
        self._online_event_sent = False
        self._offline_event_sent = False
        self._last_device_seen_monotonic = 0.0
        self._last_ping_sent_monotonic = 0.0
        self._last_pending_check_monotonic = 0.0  # static QR: throttle polling mỗi 2s
        self._pending_unlock_lock = threading.Lock()
        self._pending_unlock_in_flight = False
        self._pending_unlock_result: SessionContext | None = None
        self._last_weight_sample_monotonic = 0.0
        self._latest_shelf_weights: dict[str, float] = {}
        self._last_shelf_sample_monotonic: dict[str, float] = {}
        self._finalize_review_logged_for: str | None = None
        self._pending_baseline_unlock: tuple[SessionContext, dict] | None = None
        self._baseline_retry_at = 0.0
        self._baseline_weight_prime: _BaselineWeightPrime | None = None
        self._door_closed_event_sent_for: str | None = None
        self._door_opened_monotonic: float | None = None
        self._door_open_warning_sent = False
        self._door_stuck_open_sent = False
        self._checkout = self._create_checkout()
        self._initialize_admin_reset()

    def _create_checkout(self):
        processor = self._edge_event_processor
        self._checkout_store_unavailable = bool(isinstance(self._backend, BackendClient) and processor is not None
            and Path(processor.ledger.db_path).resolve() != Path(self._backend._queue.db_path).resolve())
        if (isinstance(self._backend, BackendClient) and processor is not None and self._weight_event_detector is not None
                and Path(processor.ledger.db_path).resolve() == Path(self._backend._queue.db_path).resolve()):
            return CheckoutCoordinator(settings=self._settings, processor=processor, detector=self._weight_event_detector,
                vision=self._shelf_vision, reconciler=self._final_reconciler, backend=self._backend, catalog=self._catalog)
        return None

    @property
    def hardware_status(self) -> HardwareStatus:
        return self._hardware

    @property
    def session(self) -> SessionContext | None:
        return self._sessions.current

    def bootstrap(self) -> None:
        self._hardware.cabinet_id = self._backend.resolve_cabinet_id() or self._hardware.cabinet_id
        self._recover_active_session()
        # Start independent reset discovery before any legacy synchronous
        # telemetry/outbox work. RESET_PENDING is not an unlockable session.
        self._poll_admin_reset()
        connected = self._bridge.connect()
        self._hardware.is_online = connected
        self._hardware.touch()
        if connected:
            self._last_device_seen_monotonic = time.monotonic()
        if connected:
            self._emit_online_event_once()
            self.request_status()
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
            force_status=True,
        )

    def _recover_active_session(self) -> None:
        recovered = self._backend.get_active_session()
        if recovered and recovered.status in {
            "shopping",
            "unlocked",
            "pending_checkout",
        }:
            self._sessions.start(recovered)
            self._hardware.active_session_id = recovered.session_id
            self._hardware.cabinet_id = recovered.cabinet_id
            self._restore_or_clear_cart(recovered.session_id)
            self._reset_weight_state()
            shelf_vision = getattr(self, "_shelf_vision", None)
            if shelf_vision is not None:
                shelf_vision.start_session(recovered.session_id)
                if shelf_vision.state is not None and shelf_vision.state.status == "door_open":
                    # The durable phase proves this session saw a real open.
                    # Backend 'shopping' alone also covers unlock-before-open.
                    recovered.door_opened_at = recovered.door_opened_at or utc_now()
            if (
                recovered.status == "pending_checkout"
                and recovered.door_closed_at is None
            ):
                # The backend state is authoritative after a restart. The
                # recovery response does not currently include closed_at, so
                # start the local finalization delay from recovery time.
                recovered.door_closed_at = utc_now()
            if recovered.status == "pending_checkout":
                self._door_closed_event_sent_for = recovered.session_id
            if getattr(self, "_checkout", None) is not None:
                restored_close = self._checkout.restore(recovered.session_id)
                if restored_close:
                    recovered.door_closed_at = recovered.door_closed_at or utc_now()
                elif recovered.status == "pending_checkout":
                    # Backend phase is proof of a previous close, but missing
                    # local evidence cannot authorize a payable final.
                    self._checkout.close(recovered.session_id, now=time.monotonic(), recovered=True)
                    self._checkout.mark_abnormal("CLOSE_RECOVERY_EVIDENCE_UNAVAILABLE")
            if recovered.door_closed_at is None and recovered.door_opened_at is not None:
                opened = getattr(getattr(self, "_checkout", None), "door_opened_unix_ms", None)
                elapsed = max(0, time.time() - opened / 1000) if opened else 0
                self._door_opened_monotonic = time.monotonic() - elapsed
                if not opened and getattr(self, "_checkout", None) is not None:
                    self._checkout.mark_abnormal("OPEN_DURATION_UNKNOWN_AFTER_RESTART")
            logger.warning(
                "Recovered active backend session after gateway restart | session=%s | status=%s",
                recovered.session_id,
                recovered.status,
            )
        elif recovered and recovered.status not in {"authorized"}:
            logger.warning(
                "Backend has an active session that cannot be safely reconstructed | session=%s | status=%s",
                recovered.session_id,
                recovered.status,
            )
        elif recovered is None and getattr(self, "_checkout", None) is not None:
            for final in self._checkout.ledger.list_session_finals():
                ack = self._backend.session_final_ack(final["session_id"])
                if not ack or ack.get("ack_state") != "COMPLETED":
                    # A committed final may have reached Backend before the Pi
                    # lost its HTTP ACK. Restore the local gate until retry ACK.
                    session = SessionContext(final["session_id"], "RECOVERED-FINAL", self._hardware.cabinet_id or "",
                        self._settings.cabinet_code, None, "pending_checkout")
                    session.door_closed_at = utc_now()
                    self._sessions.start(session)
                    self._hardware.active_session_id = session.session_id
                    self._restore_or_clear_cart(session.session_id)
                    self._checkout.restore(session.session_id)
                    logger.warning("FINAL_ACK_RECOVERY session=%s state=PHYSICAL_READY gate=SESSION_NOT_READY", session.session_id)
                    break

    def start_session_from_qr(self, qr_token: str) -> bool:
        if self._admin_reset_waiting():
            return False
        if self.session:
            logger.warning("Ignoring QR token because a session is already active")
            return False

        session = self._backend.create_session_from_qr(qr_token)
        if not session:
            logger.warning("Failed to create session from QR token")
            return False

        self._sessions.start(session)
        self._hardware.active_session_id = session.session_id
        self._hardware.cabinet_id = session.cabinet_id
        self._restore_or_clear_cart(session.session_id)
        self._reset_weight_state()
        self._prepare_unlock(session, {"qr_token": qr_token})

        self._hardware.mark_event("session_started")
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
            force_status=True,
            force_cart=True,
        )
        logger.info("Session started | session_id=%s", session.session_id)
        return True

    def request_status(self) -> bool:
        return self._bridge.send_command("STATUS")

    def request_weight_snapshot(self) -> bool:
        # UART ownership stays on the polling thread. A failed snapshot write
        # must not sleep through the bounded readiness deadline.
        return self._bridge.send_command("WEIGHT_SNAPSHOT", wait_on_failure=False)

    def request_ping(self) -> bool:
        return self._bridge.send_command("PING")

    def request_unlock(self) -> bool:
        if self._admin_reset_waiting():
            return False
        if self.session and (self.session.door_closed_at is not None or
                (getattr(self, "_checkout", None) is not None and self._checkout.boundary is not None)):
            logger.warning("UNLOCK_BLOCKED reason=previous_checkout_not_acknowledged")
            return False
        if not self.session:
            logger.warning("No active session for manual unlock")
            return False
        shelf_vision = getattr(self, "_shelf_vision", None)
        if shelf_vision is not None:
            if getattr(self, "_pending_baseline_unlock", None) is not None:
                logger.warning("Unlock blocked until fresh shelf readiness and baseline validation complete")
                return False
            state = shelf_vision.state
            if state is None or not state.baseline_valid:
                logger.warning("Unlock blocked until a valid active-shelf baseline exists")
                return False
        return self._bridge.send_command("UNLOCK")

    def _check_pending_unlock(self) -> None:
        """
        Static QR flow: Pi polling backend mỗi 2s để check có session AUTHORIZED nào
        đang chờ unlock không (user đã scan QR tĩnh trên tủ từ app).
        Nếu có, khởi động session và gửi UNLOCK qua UART cho ESP32.
        """
        if self.session:
            return  # đã có session đang chạy

        if not hasattr(self, "_pending_unlock_lock"):
            self._pending_unlock_lock = threading.Lock()
            self._pending_unlock_in_flight = False
            self._pending_unlock_result = None

        with self._pending_unlock_lock:
            pending = self._pending_unlock_result
            self._pending_unlock_result = None
        if pending is not None:
            logger.info("Pending unlock detected | session=%s", pending.session_id)
            self._start_session_from_pending(pending)
            return

        now = time.monotonic()
        if now - self._last_pending_check_monotonic < 2.0:
            return  # throttle: chỉ check mỗi 2 giây
        with self._pending_unlock_lock:
            if self._pending_unlock_in_flight:
                return
            self._pending_unlock_in_flight = True
            self._last_pending_check_monotonic = now
        threading.Thread(
            target=self._poll_pending_unlock_worker,
            name="pending-unlock-poll",
            daemon=True,
        ).start()

    def _poll_pending_unlock_worker(self) -> None:
        try:
            pending = self._backend.get_pending_unlock()
        except Exception:
            logger.exception("Pending unlock poll failed")
            pending = None
        with self._pending_unlock_lock:
            self._pending_unlock_result = pending
            self._pending_unlock_in_flight = False

    def _start_session_from_pending(self, session: SessionContext) -> None:
        """
        Khởi động session đã được tạo sẵn bởi app (static QR flow).
        Khác start_session_from_qr: session đã tồn tại trên backend, không cần tạo mới.
        """
        if (self._admin_reset_waiting() or
                (isinstance(self._backend, BackendClient) and (self._backend.reset_requested(session.session_id)
                                                            or self._backend.is_session_reset(session.session_id)))):
            logger.warning("SESSION_START_BLOCKED reason=session_reset")
            return
        if self.session is not None:
            logger.warning("SESSION_START_BLOCKED reason=previous_session_active")
            return
        self._sessions.start(session)
        self._hardware.active_session_id = session.session_id
        self._hardware.cabinet_id = session.cabinet_id
        self._restore_or_clear_cart(session.session_id)
        self._reset_weight_state()
        self._prepare_unlock(session, {"source": "static_qr"})

        self._hardware.mark_event("session_started_static_qr")
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
            force_status=True,
            force_cart=True,
        )
        logger.info("Session started (static QR) | session_id=%s", session.session_id)

    def poll_once(self) -> None:
        loop_started = time.perf_counter()
        uart_read_seconds = 0.0
        uart_lines = 0
        # Consume control-plane results BEFORE any old-session UART/fusion work.
        reset_waiting = self._poll_admin_reset()
        available_reader = getattr(self._bridge, "read_available_line", None)
        reader = available_reader or self._bridge.read_line
        # Only the buffered, nonwaiting reader is drained. Legacy adapters
        # retain their one-read protocol. Bound work so UART floods cannot
        # starve fusion, weight timers, checkout, or wake-driven HTTP delivery.
        for _ in range(64 if available_reader is not None else 1):
            read_started = time.perf_counter()
            raw_line = reader()
            uart_read_seconds += time.perf_counter() - read_started
            if raw_line is None:
                break
            if raw_line:
                uart_lines += 1
                message = parse_uart_line(raw_line)
                if message:
                    self._handle_uart_message(message)

        if self._poll_admin_reset() or reset_waiting:
            self._handle_heartbeat()
            return

        if not self._settings.background_sync_enabled:
            # Legacy synchronous mode must not drain a whole stale backlog
            # before servicing reset commands. Normal app fusion uses workers.
            self._backend.sync_pending_queue(limit=1)
            if self._poll_admin_reset():
                self._handle_heartbeat()
                return

        self._resample_quiet_weight()
        self._expire_weight_onsets(time.monotonic())
        self._advance_vision_workflow()
        self._drain_vision_candidates()
        if self._edge_event_processor is not None and not (
            getattr(self, "_shelf_vision", None) is not None
            and self._shelf_vision.has_pending_interactions
        ):
            committed = self._edge_event_processor.expire(time.monotonic())
            if committed:
                self._push_cart_after_fusion()
        self._check_pending_unlock()  # static QR flow
        self._handle_heartbeat()
        self._maybe_finalize_session()
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
        )
        now = time.monotonic()
        if now - getattr(self, "_last_gateway_timing_log_at", float("-inf")) >= 5:
            self._last_gateway_timing_log_at = now
            logger.info("GATEWAY_TIMING total_ms=%.3f uart_read_ms=%.3f uart_lines=%d",
                        (time.perf_counter() - loop_started) * 1000, uart_read_seconds * 1000, uart_lines)

    def force_finalize(self) -> None:
        if self._admin_reset_waiting():
            return
        current = self.session
        if not current:
            logger.warning("No active session to finalize")
            return
        if current.door_closed_at is None:
            logger.error("FINALIZE_REJECTED session=%s reason=no_physical_close_boundary", current.session_id)
            return
        current.next_finalize_attempt_at = 0.0
        self._advance_vision_workflow()
        self._maybe_finalize_session(force=True)

    def _handle_uart_message(self, message: UartMessage) -> None:
        self._hardware.is_online = True
        self._hardware.touch()
        self._last_device_seen_monotonic = time.monotonic()
        self._offline_event_sent = False
        if self.session:
            self.session.touch()

        if self._observe_admin_reset_uart(message):
            return

        self._emit_online_event_once()

        if message.kind == "ready":
            self._hardware.mark_event("esp32_ready")
            return

        if message.kind == "weight":
            shelf_id = message.payload.get("shelf_id")
            normalized_shelf = normalize_shelf_id(shelf_id or self._settings.primary_shelf_id)
            if normalized_shelf not in getattr(
                self._settings, "active_shelves", ("shelf_1", "shelf_2")
            ):
                return
            now = time.monotonic()
            self._last_weight_sample_monotonic = now
            if not hasattr(self, "_last_shelf_sample_monotonic"):
                self._last_shelf_sample_monotonic = {}
            self._last_shelf_sample_monotonic[normalized_shelf] = now
            try:
                self._handle_weight(
                    message.value,
                    shelf_id=normalized_shelf,
                    timestamp_monotonic=now,
                    final_sample=message.payload.get("final_sample", False),
                    sample_sequence=message.payload.get("sample_sequence"),
                )
            except TypeError:
                # Compatibility for small test/hardware adapters that implement
                # the original single-argument hook.
                if normalized_shelf == normalize_shelf_id(self._settings.primary_shelf_id):
                    self._handle_weight(message.value)
            return

        if message.kind == "door":
            self._handle_door(message.text or "")
            return

        if message.kind == "lock":
            self._handle_lock(message.text or "")
            return

        if message.kind == "relay":
            self._hardware.relay_state = (message.text or "unknown").lower()
            self._hardware.mark_event(f"relay_{self._hardware.relay_state}")
            return

        if message.kind == "status":
            self._apply_status_payload(message.payload)
            return

        if message.kind == "session":
            self._hardware.mark_event(f"esp32_session_{message.text}")
            return

        if message.kind == "error":
            if getattr(self, "_checkout", None) is not None and self.session:
                reason = message.text if message.text in {
                    "DOOR_OPEN_BEFORE_UNLOCK", "UNLOCK_SESSION_NOT_IDLE",
                } else "SENSOR_UNAVAILABLE"
                self._checkout.mark_abnormal(reason)
            self._hardware.sync_state = "failed"
            self._hardware.sync_message = message.text
            self._hardware.mark_event("hardware_error")
            logger.warning("ESP32 error: %s", message.text)

    def _handle_weight(
        self,
        weight_g: float | None,
        *,
        shelf_id: str = "shelf_1",
        timestamp_monotonic: float | None = None,
        fresh: bool = True,
        final_sample: bool = False,
        sample_sequence: int | None = None,
    ) -> None:
        if weight_g is None or not math.isfinite(weight_g):
            return
        if shelf_id not in getattr(self._settings, "active_shelves", ("shelf_1", "shelf_2")):
            return

        if not hasattr(self, "_latest_shelf_weights"):
            self._latest_shelf_weights = {}
        self._latest_shelf_weights[shelf_id] = round(weight_g, 2)
        primary_shelf = normalize_shelf_id(self._settings.primary_shelf_id)
        if shelf_id == primary_shelf:
            self._hardware.current_weight_g = round(weight_g, 2)

        if self._edge_event_processor is not None and self._weight_event_detector is not None:
            reading = WeightReading(
                    shelf_id=shelf_id,
                    weight_g=weight_g,
                    timestamp_monotonic=timestamp_monotonic if timestamp_monotonic is not None else time.monotonic(),
            )
            shelf_vision = getattr(self, "_shelf_vision", None)
            checkout = getattr(self, "_checkout", None)
            closed = checkout is not None and checkout.boundary is not None
            if closed:
                if fresh and final_sample:
                    checkout.observe_final_weight(shelf_id, reading.timestamp_monotonic, weight_g, sample_sequence=sample_sequence)
                if checkout.final_payload is not None:
                    return
            if shelf_vision is not None and (
                getattr(self, "_pending_baseline_unlock", None) is not None
                or shelf_vision.state is None or not shelf_vision.state.baseline_valid
            ):
                # Fresh UART lines during readiness are independent samples,
                # not physical shopping attempts. Quiet/cache resampling is
                # disabled throughout this pending pre-unlock phase.
                prime = getattr(self, "_baseline_weight_prime", None)
                if prime is not None and reading.timestamp_monotonic <= prime.started_at_monotonic:
                    return
                self._weight_event_detector.process(reading, baseline_only=True)
                if prime is not None and reading.timestamp_monotonic > prime.started_at_monotonic:
                    count = prime.fresh_samples.get(shelf_id, 0) + 1
                    prime.fresh_samples[shelf_id] = count
                    logger.info("BASELINE_WEIGHT_SAMPLE shelf=%s weight_g=%.2f samples=%d stable=%s",
                                shelf_id, weight_g, count, self._weight_event_detector.is_stable(shelf_id))
                if shelf_id == primary_shelf:
                    self._hardware.stable_weight_g = self._weight_event_detector.stable_weight(shelf_id)
                    self._hardware.is_weight_stable = self._weight_event_detector.is_stable(shelf_id)
                return
            self._expire_weight_onsets(reading.timestamp_monotonic)
            onset = (self._weight_event_detector.active_onset(shelf_id) if closed
                     else self._weight_event_detector.observe_onset(reading))
            if shelf_vision is not None and self.session is not None and onset is not None:
                detector = self._weight_event_detector
                shelf_vision.observe_weight_change(
                    reading, reference_weight_g=detector.reference_weight(shelf_id),
                    minimum_delta_g=detector.config.minimum_delta_g,
                    maximum_delta_g=detector.config.maximum_delta_g,
                    spread_g=detector.config.stable_max_spread_g,
                    onset=onset,
                )
            event = self._weight_event_detector.process(reading, allow_new_onset=not closed)
            if (event is None and onset is not None and shelf_vision is not None
                    and self._weight_event_detector.active_onset(shelf_id) is None):
                shelf_vision.discard_onset(onset.onset_id)
            if shelf_id == primary_shelf:
                self._hardware.stable_weight_g = self._weight_event_detector.stable_weight(shelf_id)
                self._hardware.is_weight_stable = self._weight_event_detector.is_stable(shelf_id)
            if event is not None:
                shelf_vision = getattr(self, "_shelf_vision", None)
                if shelf_vision is not None and (
                    shelf_vision.state is None or not shelf_vision.state.baseline_valid
                ):
                    # Continue real sampling/stability during baseline, but
                    # there is no shopping inventory reference to fuse yet.
                    # Never enqueue a weight that cannot have an interaction
                    # job and will merely expire into a fake unresolved cart.
                    logger.info("WEIGHT_EVENT_IGNORED_BEFORE_BASELINE event=%s shelf=%s delta_g=%.2f phase=%s",
                                event.event_id, event.shelf_id, event.delta_weight_g,
                                shelf_vision.state.status if shelf_vision.state is not None else "idle")
                    return
                if shelf_vision is not None and self.session is not None:
                    shelf_vision.submit_weight_event(event)
                committed = self._edge_event_processor.handle_weight(event)
                if committed:
                    self._push_cart_after_fusion()
            return

        # Raw load-cell telemetry is never allowed to identify a SKU or mutate
        # commerce state. A disabled/missing fusion pipeline therefore degrades
        # safely to telemetry-only operation.
        logger.warning(
            "Weight telemetry ignored for cart mutation because sensor fusion is unavailable | shelf=%s",
            shelf_id,
        )

    def _resample_quiet_weight(self) -> None:
        """Re-sample a quiet esp32_node_1 weight for stability detection.

        esp32_node_1 emits a shelf line only when its rounded value changes.
        WeightEventDetector needs several close samples, so repeating the latest
        shelf value locally lets a silent plateau become stable without
        weakening the noise/spread checks.
        """
        if getattr(self, "_pending_baseline_unlock", None) is not None:
            return  # Pre-unlock stability requires real, fresh UART samples.
        interval = self._settings.weight_stability_resample_seconds
        if interval <= 0:
            return

        now = time.monotonic()
        latest_shelf_weights = getattr(self, "_latest_shelf_weights", None)
        if latest_shelf_weights is None:
            current = self._hardware.current_weight_g
            if current is None:
                return
            latest_shelf_weights = {
                normalize_shelf_id(self._settings.primary_shelf_id): current
            }
        if not hasattr(self, "_last_shelf_sample_monotonic"):
            self._last_shelf_sample_monotonic = {
                shelf_id: self._last_weight_sample_monotonic
                for shelf_id in latest_shelf_weights
            }
        for shelf_id, weight_g in tuple(latest_shelf_weights.items()):
            last_sample = self._last_shelf_sample_monotonic.get(shelf_id, 0.0)
            if now - last_sample < interval:
                continue
            self._last_shelf_sample_monotonic[shelf_id] = now
            logger.debug("Re-sampling quiet shelf weight | shelf=%s value=%.2fg", shelf_id, weight_g)
            self._last_weight_sample_monotonic = now
            try:
                self._handle_weight(
                    weight_g, shelf_id=shelf_id, timestamp_monotonic=now, fresh=False
                )
            except TypeError:
                self._handle_weight(weight_g)

    def _handle_door(self, state: str) -> None:
        previous_state = self._hardware.door_state
        current = self.session
        logger.info(
            "DOOR_EVENT_RECEIVED session=%s state=%s previous_state=%s lock_state=%s relay_state=%s "
            "door_opened_at=%s door_closed_at=%s",
            current.session_id if current else "none", state, previous_state,
            self._hardware.lock_state, self._hardware.relay_state,
            current.door_opened_at if current else None, current.door_closed_at if current else None,
        )
        self._hardware.door_state = state
        self._hardware.mark_event(f"door_{state}")

        if not current:
            return

        if state == "open" and getattr(self, "_checkout", None) is not None and self._checkout.boundary is not None:
            self._checkout.mark_abnormal("DOOR_REOPENED_AFTER_CLOSE")
            return
        if state == "open" and current.door_opened_at is None:
            self._door_opened_monotonic = time.monotonic()
            if getattr(self, "_checkout", None) is not None:
                self._checkout.door_opened_unix_ms = time.time() * 1000
                self._checkout.persist()
            current.door_opened_at = utc_now()
            shelf_vision = getattr(self, "_shelf_vision", None)
            if shelf_vision is not None:
                shelf_vision.mark_door_opened()
            self._send_device_event("door_opened", current.session_id)

        if state == "closed":
            if current.door_opened_at is None:
                logger.info(
                    "DOOR_CLOSE_IGNORED_BEFORE_OPEN session=%s state=%s previous_state=%s "
                    "lock_state=%s relay_state=%s session_status=%s door_opened_at=%s door_closed_at=%s",
                    current.session_id, state, previous_state, self._hardware.lock_state,
                    self._hardware.relay_state, current.status, current.door_opened_at, current.door_closed_at,
                )
                return
            first_close = current.door_closed_at is None
            current.door_closed_at = current.door_closed_at or utc_now()
            checkout = getattr(self, "_checkout", None)
            if checkout is not None:
                if first_close:
                    checkout.close(current.session_id, now=time.monotonic())
                    if self._shelf_vision:
                        self._shelf_vision.mark_door_closed()
                    self.request_status()
                    self._bridge.send_command("FINAL_WEIGHT_SNAPSHOT", wait_on_failure=False)
                    self._hardware.sync_state = "finalizing"
                    self._hardware.sync_message = "Processing payment..."
                return
            # With shelf vision enabled, the backend-facing close event must be
            # emitted only after final inventory reconciliation. Sending it
            # early could make an apparently empty session complete before the
            # final camera evidence corrects the cart.
            shelf_vision = getattr(self, "_shelf_vision", None)
            if shelf_vision is not None:
                shelf_vision.mark_door_closed()
                if first_close:
                    logger.info("FINAL_RECONCILIATION_STARTED session=%s", current.session_id)
                    self._hardware.sync_state = "finalizing"
                    self._hardware.sync_message = "Checking cart..."
                    self._telemetry.push_if_needed(
                        hardware_status=self._hardware, session=current,
                        cart=self._cart, force_status=True,
                    )
                    wake = getattr(self, "_wake_backend_sync", None)
                    if wake:
                        wake()
            else:
                if self._send_device_event(
                    "door_closed",
                    current.session_id,
                    payload_json=self._door_closed_payload(),
                ):
                    self._door_closed_event_sent_for = current.session_id

    def _handle_lock(self, state: str) -> None:
        normalized = "unlocked" if state == "opened" else state
        self._hardware.lock_state = normalized
        self._hardware.mark_event(f"lock_{normalized}")
        checkout = getattr(self, "_checkout", None)
        if checkout is not None and normalized == "locked":
            checkout.confirm_lock(door_closed=self._hardware.door_state == "closed")

        current = self.session
        if current and normalized == "failed":
            self._send_device_event("unlock_failed", current.session_id, payload_json={"reason": "lock_failed"})

        # MC-38 transitions own the commerce boundary. A no-open relay timeout
        # or LOCK status cannot establish physical close, even with legacy configuration.
        if self._settings.lock_close_is_door_close and normalized == "locked":
            logger.warning("LOCK_CLOSE_FALLBACK_DISABLED reason=physical_door_close_required")

    def _apply_status_payload(self, payload: dict[str, str]) -> None:
        if "door" in payload and "lock" in payload:
            self._last_physical_status_monotonic = time.monotonic()
            self._last_physical_status_unix = utc_now().isoformat()
        if "door" in payload:
            self._hardware.door_state = payload["door"].lower()
        if "lock" in payload:
            self._hardware.lock_state = payload["lock"].lower()
        if "relay" in payload:
            self._hardware.relay_state = payload["relay"].lower()
        if "weight" in payload:
            try:
                weight_g = float(payload["weight"])
                if not math.isfinite(weight_g):
                    raise ValueError("non-finite weight")
                self._hardware.current_weight_g = weight_g
                shelf_id = normalize_shelf_id(self._settings.primary_shelf_id)
                if shelf_id in self._shelf_vision_shelf_ids():
                    now = time.monotonic()
                    self._latest_shelf_weights[shelf_id] = round(weight_g, 2)
                    self._last_shelf_sample_monotonic[shelf_id] = now
                    self._last_weight_sample_monotonic = now
                    # STATUS seeds only primary telemetry. Pre-unlock readiness
                    # requires independent SHELF_n lines, not this cache.
                    logger.info("STATUS_WEIGHT_SEEDED shelf=%s weight_g=%.2f", shelf_id, weight_g)
            except (TypeError, ValueError):
                logger.warning("Invalid weight in STATUS payload: %s", payload["weight"])
        self._hardware.mark_event("status_sync")
        checkout = getattr(self, "_checkout", None)
        if checkout is not None:
            checkout.confirm_lock(door_closed=payload.get("door") == "closed" and payload.get("lock") == "locked")

    def _maybe_finalize_session(self, force: bool = False) -> None:
        if self._admin_reset_waiting():
            return
        current = self.session
        self._check_open_door_duration()
        if current and current.door_closed_at and getattr(self, "_checkout_store_unavailable", False):
            self._hardware.sync_state = "review_required"
            self._hardware.sync_message = "Atomic checkout requires Ledger and Outbox in the same SQLite database"
            return
        checkout = getattr(self, "_checkout", None)
        if checkout is not None and current is not None:
            if checkout.boundary is None:
                for shelf in self._settings.active_shelves:
                    actual = self._weight_event_detector.stable_weight(shelf)
                    if actual is not None and self._weight_event_detector.is_stable(shelf):
                        checkout.observe_drift(shelf, actual)
                return
            now = time.monotonic()
            if now >= checkout.next_snapshot and not checkout.final_payload:
                self._bridge.send_command("FINAL_WEIGHT_SNAPSHOT", wait_on_failure=False)
                checkout.next_snapshot = now + self._settings.baseline_weight_snapshot_interval_ms / 1000
            result = checkout.advance(now)
            if result:
                self._hardware.sync_state = "review_required" if result["final_status"] == "REVIEW_REQUIRED" else "physical_ready"
                self._hardware.sync_message = ",".join(result["reasons"]) or "Final committed; waiting for Backend ACK"
                ack = self._backend.session_final_ack(current.session_id)
                if ack and ack.get("ack_state") == "COMPLETED":
                    if (checkout.lock_confirmed and not checkout.abnormal
                            and self._hardware.door_state == "closed" and self._hardware.lock_state == "locked"):
                        logger.info("SESSION_READY session=%s final_event=%s", current.session_id, result["final_event_id"])
                        self._end_session_locally()
                    else:
                        self._hardware.sync_state = "review_required"
                        self._hardware.sync_message = "Payment acknowledged; cabinet safety must be reconfirmed before admission"
            return
        if not current or current.door_closed_at is None:
            return

        now = time.monotonic()
        if not force:
            if current.finalize_started:
                return
            if now < current.next_finalize_attempt_at:
                return
            closed_age = utc_now() - current.door_closed_at
            if closed_age.total_seconds() < self._settings.session_finalize_delay_seconds:
                return

        shelf_vision = getattr(self, "_shelf_vision", None)
        if shelf_vision is not None:
            state = shelf_vision.state
            if state is None or state.status != "reconciled":
                self._hardware.sync_state = "final_vision_pending"
                self._hardware.sync_message = "waiting for stable active-shelf final reconciliation"
                return
            if getattr(self, "_door_closed_event_sent_for", None) != current.session_id:
                self._hardware.sync_state = "final_vision_pending"
                self._hardware.sync_message = "waiting to persist reconciled door-close event"
                return

        if (
            getattr(self._settings, "block_finalize_on_uncertain", True)
            and self._cart.uncertain_events > 0
        ):
            first_review_notice = (
                getattr(self, "_finalize_review_logged_for", None)
                != current.session_id
            )
            if first_review_notice:
                logger.error(
                    "Cart finalization blocked: unresolved physical events require review | "
                    "session=%s | uncertain_events=%d | items=%d",
                    current.session_id,
                    self._cart.uncertain_events,
                    self._cart.total_quantity,
                )
                self._finalize_review_logged_for = current.session_id
            self._hardware.sync_state = "review_required"
            self._hardware.sync_message = (
                f"uncertain_events={self._cart.uncertain_events}; automatic checkout blocked"
            )
            if first_review_notice:
                self._hardware.mark_event("cart_review_required")
                self._telemetry.push_if_needed(
                    hardware_status=self._hardware,
                    session=current,
                    cart=self._cart,
                    force_status=True,
                    force_cart=True,
                )
            return

        if self._cart.is_empty():
            logger.warning(
                "Session closed with empty temp cart. Ending local session after door_closed event."
            )
            self._end_session_locally()
            return

        if not current.cart_ready_sent:
            sent = self._send_device_event(
                "cart_ready",
                current.session_id,
                payload_json={
                    "item_count": self._cart.total_quantity,
                    "subtotal": self._cart.subtotal,
                },
            )
            current.cart_ready_sent = sent
            if not sent:
                current.next_finalize_attempt_at = now + 5.0
                return

        self._sessions.mark_finalize_started()
        payload = self._cart.to_finalize_payload(
            source="raspberry_pi_gateway",
            confidence=self._settings.default_confidence,
            note=f"uncertain_events={self._cart.uncertain_events}",
        )
        response = self._backend.finalize_cart(
            session_id=current.session_id,
            payload=payload,
            idempotency_key=f"finalize-{current.session_id}",
        )
        wake = getattr(self, "_wake_backend_sync", None)
        if wake:
            wake()
        if response:
            logger.info("Cart finalized successfully | session=%s", current.session_id)
            self._hardware.mark_event("cart_finalized")
            self._end_session_locally()
            return

        logger.warning("Cart finalization failed | session=%s", current.session_id)
        self._sessions.mark_finalize_retry(now + 5.0)

    def _check_open_door_duration(self) -> None:
        opened = getattr(self, "_door_opened_monotonic", None)
        if opened is None or self.session is None or self._hardware.door_state != "open":
            return
        elapsed_ms = (time.monotonic() - opened) * 1000
        for threshold, attr, event in (
            (self._settings.door_open_warning_ms, "_door_open_warning_sent", "door_open_warning"),
            (self._settings.door_stuck_open_ms, "_door_stuck_open_sent", "stuck_open"),
        ):
            if elapsed_ms >= threshold and not getattr(self, attr, False):
                setattr(self, attr, True)
                self._send_device_event(event, self.session.session_id, payload_json={"open_duration_ms": elapsed_ms})
                if event == "stuck_open":
                    self._hardware.sync_state = "stuck_open"
                    checkout = getattr(self, "_checkout", None)
                    if checkout:
                        checkout.mark_abnormal("STUCK_OPEN")
                logger.warning("DOOR_SAFETY session=%s event=%s elapsed_ms=%.3f", self.session.session_id, event, elapsed_ms)

    def _handle_heartbeat(self) -> None:
        now = time.monotonic()

        if self._hardware.is_online and self._last_device_seen_monotonic:
            age = now - self._last_device_seen_monotonic
            if age >= self._settings.heartbeat_interval_seconds * 2 and not self._offline_event_sent:
                if getattr(self, "_checkout", None) is not None and self.session and not self._admin_reset_waiting():
                    self._checkout.mark_abnormal("SENSOR_UNAVAILABLE")
                self._hardware.is_online = False
                self._hardware.mark_event("device_offline")
                # The UART owner must not enter the HTTP delivery gate while
                # administrative cleanup is waiting for in-flight HTTP.
                if not self._admin_reset_waiting():
                    self._send_device_event("device_offline", session_id=None, payload_json={"reason": "heartbeat_timeout"})
                self._offline_event_sent = True
                self._online_event_sent = False

        if now - self._last_ping_sent_monotonic >= self._settings.heartbeat_interval_seconds:
            self.request_ping()
            self._last_ping_sent_monotonic = now

    def _end_session_locally(self, *, publish_telemetry: bool = True) -> None:
        self._cart.clear()
        if self._edge_event_processor is not None:
            self._edge_event_processor.end_session()
        shelf_vision = getattr(self, "_shelf_vision", None)
        if shelf_vision is not None:
            shelf_vision.end_session()
        self._hardware.active_session_id = None
        self._sessions.clear()
        self._finalize_review_logged_for = None
        self._door_closed_event_sent_for = None
        self._checkout = self._create_checkout()
        self._door_opened_monotonic = None
        self._door_open_warning_sent = self._door_stuck_open_sent = False
        if publish_telemetry:
            self._telemetry.push_if_needed(
                hardware_status=self._hardware,
                session=None,
                cart=self._cart,
                force_status=True,
                force_cart=True,
            )

    def _prepare_unlock(self, session: SessionContext, payload: dict) -> None:
        if getattr(self, "_shelf_vision", None) is None:
            self._send_unlock(session, payload)
            return
        restored = self._shelf_vision.start_session(session.session_id)
        if restored:
            self._send_unlock(session, {**payload, "baseline": "recovered"})
            return
        self._pending_baseline_unlock = (session, payload)
        self._start_baseline_weight_prime(session)
        self._hardware.lock_state = "baseline_pending"
        self._hardware.sync_state = "baseline_pending"
        self._hardware.sync_message = "waiting for stable shelves and baseline inventory"
        self._advance_vision_workflow()

    def _start_baseline_weight_prime(self, session: SessionContext) -> None:
        now = time.monotonic()
        self._baseline_weight_prime = _BaselineWeightPrime(now, now)
        self._baseline_retry_at = 0.0
        if self._weight_event_detector is not None:
            # Discard pre-session proof, not sensor calibration. Each active
            # shelf must fill its unchanged stable window from new UART lines.
            self._weight_event_detector.reset()
        logger.info("BASELINE_WEIGHT_PRIME_STARTED session=%s shelves=%s timeout_ms=%d",
                    session.session_id, list(self._shelf_vision_shelf_ids()),
                    self._settings.baseline_weight_prime_timeout_ms)

    def _advance_baseline_weight_prime(self, now: float) -> bool:
        prime = getattr(self, "_baseline_weight_prime", None)
        if prime is None or prime.timed_out:
            return False
        ready = self._all_shelves_stable()
        if (prime.ready_at_monotonic is None or not ready) and (
            now - prime.started_at_monotonic
        ) * 1000 >= self._settings.baseline_weight_prime_timeout_ms:
            missing = [shelf for shelf in self._shelf_vision_shelf_ids()
                       if not self._baseline_shelf_ready(shelf)]
            prime.timed_out = True
            self._hardware.sync_state = "baseline_weight_blocked"
            self._hardware.sync_message = f"unlock blocked: missing or unstable shelf weights: {', '.join(missing)}"
            logger.error("BASELINE_WEIGHT_PRIME_TIMEOUT session=%s missing_or_unstable=%s attempts=%d",
                         self.session.session_id if self.session else None, missing, prime.attempts)
            return False
        for shelf in self._shelf_vision_shelf_ids():
            if self._baseline_shelf_ready(shelf):
                if shelf not in prime.ready_shelves:
                    prime.ready_shelves.add(shelf)
                    logger.info("BASELINE_WEIGHT_READY shelf=%s samples=%d", shelf, prime.fresh_samples[shelf])
            else:
                prime.ready_shelves.discard(shelf)
        if ready:
            prime.ready_at_monotonic = prime.ready_at_monotonic or now
            return True
        if now >= prime.next_request_at_monotonic:
            prime.attempts += 1
            # Schedule before writing so failed commands cannot flood UART.
            prime.next_request_at_monotonic = now + self._settings.baseline_weight_snapshot_interval_ms / 1000
            sent = self.request_weight_snapshot()
            logger.info("WEIGHT_SNAPSHOT_REQUESTED attempt=%d sent=%s", prime.attempts, sent)
        return False

    def _baseline_shelf_ready(self, shelf_id: str) -> bool:
        prime = getattr(self, "_baseline_weight_prime", None)
        detector = self._weight_event_detector
        return bool(prime is not None and not prime.timed_out and detector is not None
                    and prime.fresh_samples.get(shelf_id, 0) >= detector.config.stable_window_size
                    and detector.is_stable(shelf_id))

    def _send_unlock(self, session: SessionContext, payload: dict) -> bool:
        checkout = getattr(self, "_checkout", None)
        if checkout is not None:
            weights = {shelf: weight for shelf in self._settings.active_shelves
                       if (weight := self._weight_event_detector.stable_weight(shelf)) is not None}
            checkout.begin(session.session_id, weights)
        if self._bridge.send_command("UNLOCK"):
            self._hardware.lock_state = "unlocking"
            self._hardware.sync_state = "idle"
            self._hardware.sync_message = None
            self._send_device_event(
                event_type="unlock_sent",
                session_id=session.session_id,
                payload_json=payload,
            )
            return True
        self._hardware.lock_state = "failed"
        self._send_device_event(
            event_type="unlock_failed",
            session_id=session.session_id,
            payload_json={**payload, "reason": "serial_unavailable"},
        )
        return False

    def _all_shelves_stable(self) -> bool:
        if getattr(self, "_shelf_vision", None) is None:
            return True
        detector = self._weight_event_detector
        state = self._shelf_vision.state
        if detector is None or state is None:
            return False
        if getattr(detector, "has_active_onsets", False):
            return False  # A stable window alone is not yet WeightSettled.
        if getattr(self, "_pending_baseline_unlock", None) is not None:
            return all(self._baseline_shelf_ready(shelf) for shelf in self._shelf_vision_shelf_ids())
        return all(
            detector.is_stable(shelf_id)
            for shelf_id in self._shelf_vision_shelf_ids()
        )

    def _shelf_vision_shelf_ids(self) -> tuple[str, ...]:
        shelf_vision = getattr(self, "_shelf_vision", None)
        if shelf_vision is not None and hasattr(shelf_vision, "active_shelves"):
            return shelf_vision.active_shelves
        state = shelf_vision.state if shelf_vision else None
        if state and state.baseline:
            return tuple(state.baseline)
        return tuple(getattr(self._settings, "active_shelves", ("shelf_1", "shelf_2")))

    def _advance_vision_workflow(self) -> None:
        vision = getattr(self, "_shelf_vision", None)
        # AI may be running before authorization starts a shelf vision session.
        if vision is None or vision.state is None:
            return

        pending_unlock = self._pending_baseline_unlock
        if pending_unlock is not None:
            now = time.monotonic()
            weights_ready = self._advance_baseline_weight_prime(now)
            if weights_ready and now >= self._baseline_retry_at:
                if vision.request_baseline():
                    for shelf_id in self._shelf_vision_shelf_ids():
                        logger.info("BASELINE_AUTO_TRIGGERED session=%s shelf=%s",
                                    pending_unlock[0].session_id, shelf_id)
            baseline_result = vision.poll_baseline()
            if weights_ready and (baseline_result is True or vision.state.baseline_valid):
                session, payload = pending_unlock
                self._pending_baseline_unlock = None
                self._baseline_weight_prime = None
                self._send_unlock(session, {**payload, "baseline": "captured"})
            elif baseline_result is False:
                prime = getattr(self, "_baseline_weight_prime", None)
                if prime is None or not prime.timed_out:
                    self._hardware.sync_state = "baseline_invalid"
                    self._hardware.sync_message = "unlock blocked: invalid active-shelf baseline"
                self._baseline_retry_at = now + 1.0

        if self._edge_event_processor is not None:
            if getattr(self, "_checkout", None) is not None and self._checkout.final_payload is not None:
                return
            for candidate in vision.poll_interactions():
                committed = self._edge_event_processor.handle_vision(candidate)
                reconcile = getattr(vision, "reconcile_interaction", None)
                corrections = reconcile(candidate) if reconcile is not None else []
                if corrections:
                    recovered = self._edge_event_processor.commit_reconciliation(corrections)
                    committed.extend(recovered)
                    logger.info("INTERACTION_RECONCILIATION_COMMITTED session=%s results=%d",
                                vision.state.session_id, len(recovered))
                acknowledge = getattr(vision, "acknowledge_interaction", None)
                if acknowledge is not None:
                    acknowledge(candidate)
                if committed:
                    # Queue each committed cart state while shopping, even if
                    # several inference jobs finish in the same UART poll.
                    self._push_cart_after_fusion()

        current = self.session
        state = vision.state
        if getattr(self, "_checkout", None) is not None:
            return
        if (
            current is not None
            and current.door_closed_at is None
            and state is not None
            and state.status
            in {"door_closed", "final_pending", "final_ready", "final_invalid", "reconciled"}
        ):
            # The locally persisted vision phase survives a restart even when
            # the reconciled backend door-close event had not yet been queued.
            current.door_closed_at = utc_now()
        if (
            current is None
            or current.door_closed_at is None
            or state is None
            or not state.baseline_valid
            or vision.has_pending_interactions
            or not self._all_shelves_stable()
        ):
            return
        if state.status in {"active", "door_open", "door_closed"}:
            vision.request_final_inventory()
            return
        if state.status == "reconciled":
            self._send_reconciled_door_closed(current)
            return
        if state.status == "final_pending":
            final_inventory = vision.poll_final_inventory()
            if final_inventory is None:
                return
        elif state.status in {"final_ready", "final_invalid"}:
            # Recovery may resume in this narrow durable state if the Pi
            # restarted after saving final frames but before ledger commit.
            final_inventory = state.final
        else:
            return
        if self._edge_event_processor is None or self._final_reconciler is None:
            return
        # Flush any weight evidence that did not receive a usable burst result
        # before comparing the immutable ledger to the final shelf counts.
        self._edge_event_processor.expire(time.monotonic() + self._settings.fusion_time_window_ms / 1000.0 + 0.001)
        results = self._final_reconciler.reconcile(
            session_id=current.session_id,
            baseline=state.baseline,
            final=final_inventory,
            ledger_results=self._edge_event_processor.session_results(),
        )
        if self._edge_event_processor.commit_reconciliation(results):
            self._push_cart_after_fusion()
        vision.mark_reconciled()
        logger.info(
            "FINAL_RECONCILIATION_COMPLETED session=%s unresolved=%d quantity=%d",
            current.session_id, self._cart.uncertain_events, self._cart.total_quantity,
        )
        self._send_reconciled_door_closed(current)

    def _send_reconciled_door_closed(self, current: SessionContext) -> bool:
        if getattr(self, "_door_closed_event_sent_for", None) == current.session_id:
            return True
        sent = self._send_device_event(
            "door_closed",
            current.session_id,
            payload_json=self._door_closed_payload(source="final_reconciliation"),
            correlation_id=f"door_closed:{current.session_id}:final_reconciliation",
            idempotency_key=f"door-closed-final:{current.session_id}",
        )
        if sent:
            self._door_closed_event_sent_for = current.session_id
        return sent

    def _restore_or_clear_cart(self, session_id: str) -> None:
        edge_processor = getattr(self, "_edge_event_processor", None)
        if edge_processor is None:
            self._cart.clear()
            return
        self._cart = edge_processor.start_session(session_id)

    def _reset_weight_state(self) -> None:
        detector = getattr(self, "_weight_event_detector", None)
        if detector is not None:
            # Preserve only plateaus that the detector had already proven
            # stable. A single cached UART reading must never satisfy the
            # before-unlock active-shelf stability gate.
            stable_weights: dict[str, float] = {}
            for shelf_id in getattr(self, "_latest_shelf_weights", {}):
                if detector.is_stable(shelf_id):
                    weight_g = detector.stable_weight(shelf_id)
                    if weight_g is not None:
                        stable_weights[shelf_id] = weight_g
            detector.reset(stable_weights)

    def _drain_vision_candidates(self) -> None:
        if self._vision_candidate_store is None or self._edge_event_processor is None:
            return
        for candidate in self._vision_candidate_store.drain():
            if candidate.timestamp_monotonic < getattr(self, "_admin_reset_cutoff", 0):
                continue
            if self._edge_event_processor.handle_vision(candidate):
                self._push_cart_after_fusion()

    def _expire_weight_onsets(self, now: float) -> None:
        detector = getattr(self, "_weight_event_detector", None)
        processor = getattr(self, "_edge_event_processor", None)
        if detector is None or processor is None:
            return
        for onset in detector.expire_onsets(now):
            vision = getattr(self, "_shelf_vision", None)
            if vision is not None:
                vision.discard_onset(onset.onset_id)
            if self.session is not None and (vision is None or (vision.state and vision.state.baseline_valid)):
                if processor.handle_weight_timeout(onset):
                    self._push_cart_after_fusion()

    def _push_cart_after_fusion(self) -> None:
        self._hardware.mark_event("fusion_event_committed")
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
            force_weight=True,
            force_cart=True,
        )
        # Product evidence is already durable, and telemetry has now queued
        # the matching cart snapshot. HTTP runs only in the sync worker.
        wake = getattr(self, "_wake_backend_sync", None)
        if wake is not None:
            wake()

    def _door_closed_payload(
        self,
        *,
        forced: bool = False,
        source: str | None = None,
    ) -> dict:
        uncertain_events = self._cart.uncertain_events
        payload = {
            # An empty inferred cart is trustworthy only when every observed
            # physical delta was resolved. Otherwise backend must keep the
            # session pending instead of silently completing it.
            "empty_cart": self._cart.is_empty() and uncertain_events == 0,
            "uncertain_events": uncertain_events,
        }
        if forced:
            payload["forced"] = True
        if source:
            payload["source"] = source
        return payload

    def _emit_online_event_once(self) -> None:
        if self._online_event_sent:
            return
        sent = self._send_device_event("device_online", session_id=None, payload_json={"cabinet_code": self._settings.cabinet_code})
        if sent:
            self._online_event_sent = True

    def _send_device_event(
        self,
        event_type: str,
        session_id: str | None,
        payload_json: dict | None = None,
        *,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        event_id: str | None = None,
    ) -> bool:
        request = {
            "event_type": event_type,
            "session_id": session_id,
            "payload_json": payload_json,
            "correlation_id": correlation_id
            or f"{event_type}:{session_id or 'cabinet'}:{int(time.time() * 1000)}",
        }
        if idempotency_key is not None:
            request["idempotency_key"] = idempotency_key
        if event_id is not None:
            request["event_id"] = event_id
        return self._backend.send_device_event(**request)
