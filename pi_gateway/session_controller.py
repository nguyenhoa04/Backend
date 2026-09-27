from __future__ import annotations

import logging
import time

from ai_weight_fusion import AiWeightFusion
from backend_client import BackendClient
from config import Settings
from esp32_bridge import Esp32Bridge
from models import HardwareStatus, SessionContext, UartMessage, WeightDetection
from product_catalog import ProductCatalog
from session_context import SessionContextStore
from stable_weight import StableWeightEngine
from telemetry_service import TelemetryService
from temp_cart import TempCart
from uart_parser import parse_uart_line
from utils import utc_now


logger = logging.getLogger(__name__)


class SessionController:
    def __init__(
        self,
        *,
        settings: Settings,
        bridge: Esp32Bridge,
        backend: BackendClient,
        catalog: ProductCatalog,
        ai_weight_fusion: AiWeightFusion | None = None,
    ) -> None:
        self._settings = settings
        self._bridge = bridge
        self._backend = backend
        self._catalog = catalog
        self._ai_weight_fusion = ai_weight_fusion
        self._telemetry = TelemetryService(settings, backend)
        self._cart = TempCart()
        self._sessions = SessionContextStore()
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
        self._last_pending_check_monotonic = 0.0  # static QR: throttle polling mỗi 2s
        self._last_direct_product_weight_g: float | None = None
        self._last_weight_sample_monotonic = 0.0
        self._finalize_review_logged_for: str | None = None

    @property
    def hardware_status(self) -> HardwareStatus:
        return self._hardware

    @property
    def session(self) -> SessionContext | None:
        return self._sessions.current

    def bootstrap(self) -> None:
        self._backend.sync_pending_queue()
        self._hardware.cabinet_id = self._backend.resolve_cabinet_id() or self._hardware.cabinet_id
        self._recover_active_session()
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
        if recovered and recovered.status in {"shopping", "unlocked"}:
            self._sessions.start(recovered)
            self._hardware.active_session_id = recovered.session_id
            self._hardware.cabinet_id = recovered.cabinet_id
            self._cart.clear()
            if getattr(self, "_ai_weight_fusion", None) is not None:
                self._ai_weight_fusion.reset()
            self._weight_engine.reset(
                initial_baseline_g=self._hardware.stable_weight_g or self._hardware.current_weight_g
            )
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

    def start_session_from_qr(self, qr_token: str) -> bool:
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
        self._cart.clear()
        if getattr(self, "_ai_weight_fusion", None) is not None:
            self._ai_weight_fusion.reset()
        self._weight_engine.reset(
            initial_baseline_g=self._hardware.stable_weight_g or self._hardware.current_weight_g
        )

        if self._bridge.send_command("UNLOCK"):
            self._hardware.lock_state = "unlocking"
            self._send_device_event(
                event_type="unlock_sent",
                session_id=session.session_id,
                payload_json={"qr_token": qr_token},
            )
        else:
            self._hardware.lock_state = "failed"
            self._send_device_event(
                event_type="unlock_failed",
                session_id=session.session_id,
                payload_json={"reason": "serial_unavailable"},
            )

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

    def request_ping(self) -> bool:
        return self._bridge.send_command("PING")

    def request_unlock(self) -> bool:
        if not self.session:
            logger.warning("No active session for manual unlock")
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

        now = time.monotonic()
        if now - self._last_pending_check_monotonic < 2.0:
            return  # throttle: chỉ check mỗi 2 giây
        self._last_pending_check_monotonic = now

        pending = self._backend.get_pending_unlock()
        if pending:
            logger.info("Pending unlock detected | session=%s", pending.session_id)
            self._start_session_from_pending(pending)

    def _start_session_from_pending(self, session: SessionContext) -> None:
        """
        Khởi động session đã được tạo sẵn bởi app (static QR flow).
        Khác start_session_from_qr: session đã tồn tại trên backend, không cần tạo mới.
        """
        self._sessions.start(session)
        self._hardware.active_session_id = session.session_id
        self._hardware.cabinet_id = session.cabinet_id
        self._cart.clear()
        if getattr(self, "_ai_weight_fusion", None) is not None:
            self._ai_weight_fusion.reset()
        self._weight_engine.reset(
            initial_baseline_g=self._hardware.stable_weight_g or self._hardware.current_weight_g
        )

        if self._bridge.send_command("UNLOCK"):
            self._hardware.lock_state = "unlocking"
            self._send_device_event(
                event_type="unlock_sent",
                session_id=session.session_id,
                payload_json={"source": "static_qr"},
            )
        else:
            self._hardware.lock_state = "failed"
            self._send_device_event(
                event_type="unlock_failed",
                session_id=session.session_id,
                payload_json={"reason": "serial_unavailable", "source": "static_qr"},
            )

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
        self._backend.sync_pending_queue()
        raw_line = self._bridge.read_line()
        if raw_line:
            message = parse_uart_line(raw_line)
            if message:
                self._handle_uart_message(message)

        self._resample_quiet_weight()
        self._check_pending_unlock()  # static QR flow
        self._handle_heartbeat()
        self._maybe_finalize_session()
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
        )

    def force_finalize(self) -> None:
        current = self.session
        if not current:
            logger.warning("No active session to finalize")
            return
        if current.door_closed_at is None:
            sent = self._send_device_event(
                "door_closed",
                current.session_id,
                payload_json=self._door_closed_payload(
                    forced=True,
                    source="gateway_console",
                ),
            )
            if not sent:
                logger.warning(
                    "Cannot force finalize because door_closed could not be queued | session=%s",
                    current.session_id,
                )
                return
            current.door_closed_at = utc_now()
        current.next_finalize_attempt_at = 0.0
        self._maybe_finalize_session(force=True)

    def _handle_uart_message(self, message: UartMessage) -> None:
        self._hardware.is_online = True
        self._hardware.touch()
        self._last_device_seen_monotonic = time.monotonic()
        self._offline_event_sent = False
        self._emit_online_event_once()

        if self.session:
            self.session.touch()

        if message.kind == "ready":
            self._hardware.mark_event("esp32_ready")
            return

        if message.kind == "weight":
            shelf_id = message.payload.get("shelf_id")
            if shelf_id is not None and shelf_id != self._settings.primary_shelf_id:
                logger.debug(
                    "Ignoring non-primary shelf weight | shelf=%s | primary=%s | value=%s",
                    shelf_id,
                    self._settings.primary_shelf_id,
                    message.value,
                )
                return
            self._last_weight_sample_monotonic = time.monotonic()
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
            self._hardware.sync_state = "failed"
            self._hardware.sync_message = message.text
            self._hardware.mark_event("hardware_error")
            logger.warning("ESP32 error: %s", message.text)

    def _handle_weight(self, weight_g: float | None) -> None:
        if weight_g is None:
            return

        self._hardware.current_weight_g = round(weight_g, 2)

        if self._settings.direct_loadcell_cart_enabled and self._handle_direct_loadcell_cart(weight_g):
            self._hardware.stable_weight_g = self._weight_engine.current_stable_weight_g
            self._hardware.baseline_weight_g = self._weight_engine.baseline_weight_g
            self._hardware.is_weight_stable = self._weight_engine.is_weight_stable
            return

        detection = self._weight_engine.process_weight(weight_g, self._cart)
        self._hardware.stable_weight_g = self._weight_engine.current_stable_weight_g
        self._hardware.baseline_weight_g = self._weight_engine.baseline_weight_g
        self._hardware.is_weight_stable = self._weight_engine.is_weight_stable

        if detection:
            self._apply_weight_detection(detection)

    def _resample_quiet_weight(self) -> None:
        """Re-sample a quiet esp32_node_1 weight for stability detection.

        esp32_node_1 emits a shelf line only when its rounded value changes.
        StableWeightEngine needs several close samples, so repeating the latest
        primary-shelf value locally lets a silent plateau become stable without
        weakening the noise/spread checks.
        """
        current_weight_g = self._hardware.current_weight_g
        if current_weight_g is None:
            return

        interval = self._settings.weight_stability_resample_seconds
        if interval <= 0:
            return

        now = time.monotonic()
        if now - self._last_weight_sample_monotonic < interval:
            return

        self._last_weight_sample_monotonic = now
        logger.debug("Re-sampling quiet primary shelf weight | value=%.2fg", current_weight_g)
        self._handle_weight(current_weight_g)

    def _handle_direct_loadcell_cart(self, weight_g: float) -> bool:
        products = self._catalog.all_products()
        if not products:
            return False

        product = products[0]
        normalized_weight_g = abs(weight_g)
        product_min_g = product.unit_weight_grams - product.tolerance_grams
        product_max_g = product.unit_weight_grams + product.tolerance_grams
        product_on_shelf = product_min_g <= normalized_weight_g <= product_max_g
        shelf_empty = normalized_weight_g <= self._settings.direct_loadcell_empty_threshold_g

        current = self.session

        if not product_on_shelf and not shelf_empty:
            return False

        if product_on_shelf:
            self._last_direct_product_weight_g = round(normalized_weight_g, 2)
            if current and self._cart.quantity_of(product.sku) > 0:
                if self._cart.remove_item(product.sku, 1):
                    logger.info(
                        "Direct loadcell cart remove | weight=%.2fg | sku=%s",
                        normalized_weight_g,
                        product.sku,
                    )
                    self._hardware.mark_event("temp_cart_put_back")
                    self._telemetry.push_if_needed(
                        hardware_status=self._hardware,
                        session=current,
                        cart=self._cart,
                        force_weight=True,
                        force_cart=True,
                    )
            return True

        if shelf_empty and current and self._cart.quantity_of(product.sku) == 0:
            if self._last_direct_product_weight_g is None:
                logger.info(
                    "Direct loadcell cart waiting for product baseline | empty_weight=%.2fg | sku=%s",
                    normalized_weight_g,
                    product.sku,
                )
                return True

            self._cart.add_item(product, 1)
            logger.info(
                "Direct loadcell cart add | last_product_weight=%.2fg | current_weight=%.2fg | sku=%s",
                self._last_direct_product_weight_g,
                normalized_weight_g,
                product.sku,
            )
            self._hardware.mark_event("temp_cart_pickup")
            self._telemetry.push_if_needed(
                hardware_status=self._hardware,
                session=current,
                cart=self._cart,
                force_weight=True,
                force_cart=True,
            )
            return True

        return True

    def _handle_door(self, state: str) -> None:
        self._hardware.door_state = state
        self._hardware.mark_event(f"door_{state}")

        current = self.session
        if not current:
            return

        if state == "open" and current.door_opened_at is None:
            current.door_opened_at = utc_now()
            self._send_device_event("door_opened", current.session_id)

        if state == "closed":
            current.door_closed_at = utc_now()
            self._send_device_event(
                "door_closed",
                current.session_id,
                payload_json=self._door_closed_payload(),
            )

    def _handle_lock(self, state: str) -> None:
        normalized = "unlocked" if state == "opened" else state
        self._hardware.lock_state = normalized
        self._hardware.mark_event(f"lock_{normalized}")

        current = self.session
        if current and normalized == "failed":
            self._send_device_event("unlock_failed", current.session_id, payload_json={"reason": "lock_failed"})

        # esp32_node_1 has an MC-38 door sensor. Its relay re-locks after five
        # seconds even while the door remains open, so DOOR: closed must be the
        # authoritative close signal. Keep this path only for legacy firmware.
        if (
            self._settings.lock_close_is_door_close
            and current
            and normalized == "locked"
            and self._hardware.active_session_id
        ):
            logger.info("Lock re-locked after unlock; treating as door closed and triggering finalize")
            current.door_closed_at = utc_now()
            self._send_device_event(
                "door_closed",
                current.session_id,
                payload_json=self._door_closed_payload(source="legacy_lock_fallback"),
            )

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
        logger.info("Weight detection | %s", detection.to_dict())

        if self._ai_weight_fusion is not None:
            detection = self._ai_weight_fusion.fuse(detection, self._cart)
            logger.info("Fused detection | %s", detection.to_dict())

        if detection.confidence == "uncertain" or not detection.sku:
            self._cart.increment_uncertain()
            self._hardware.mark_event("uncertain_weight_delta")
            self._telemetry.push_if_needed(
                hardware_status=self._hardware,
                session=self.session,
                cart=self._cart,
                force_weight=True,
            )
            return

        product = self._catalog.get_by_sku(detection.sku)
        if not product:
            self._cart.increment_uncertain()
            return

        applied = False
        if detection.direction == "pickup":
            self._cart.add_item(product, detection.quantity)
            applied = True
        elif detection.direction == "put_back":
            applied = self._cart.remove_item(product.sku, detection.quantity)

        detection.applied = applied
        self._hardware.mark_event(f"temp_cart_{detection.direction}")
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=self.session,
            cart=self._cart,
            force_weight=True,
            force_cart=True,
        )

    def _maybe_finalize_session(self, force: bool = False) -> None:
        current = self.session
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
        if response:
            logger.info("Cart finalized successfully | session=%s", current.session_id)
            self._hardware.mark_event("cart_finalized")
            self._end_session_locally()
            return

        logger.warning("Cart finalization failed | session=%s", current.session_id)
        self._sessions.mark_finalize_retry(now + 5.0)

    def _handle_heartbeat(self) -> None:
        now = time.monotonic()

        if self._hardware.is_online and self._last_device_seen_monotonic:
            age = now - self._last_device_seen_monotonic
            if age >= self._settings.heartbeat_interval_seconds * 2 and not self._offline_event_sent:
                self._hardware.is_online = False
                self._hardware.mark_event("device_offline")
                self._send_device_event("device_offline", session_id=None, payload_json={"reason": "heartbeat_timeout"})
                self._offline_event_sent = True
                self._online_event_sent = False

        if now - self._last_ping_sent_monotonic >= self._settings.heartbeat_interval_seconds:
            self.request_ping()
            self._last_ping_sent_monotonic = now

    def _end_session_locally(self) -> None:
        self._cart.clear()
        if getattr(self, "_ai_weight_fusion", None) is not None:
            self._ai_weight_fusion.reset()
        self._hardware.active_session_id = None
        self._weight_engine.reset(initial_baseline_g=self._hardware.stable_weight_g)
        self._sessions.clear()
        self._finalize_review_logged_for = None
        self._telemetry.push_if_needed(
            hardware_status=self._hardware,
            session=None,
            cart=self._cart,
            force_status=True,
            force_cart=True,
        )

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
    ) -> bool:
        return self._backend.send_device_event(
            event_type=event_type,
            session_id=session_id,
            payload_json=payload_json,
            correlation_id=f"{event_type}:{session_id or 'cabinet'}:{int(time.time() * 1000)}",
        )
