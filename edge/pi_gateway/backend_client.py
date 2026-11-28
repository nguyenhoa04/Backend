from __future__ import annotations

import logging
import time
import threading
from concurrent.futures import Future
from urllib.parse import urlencode
from typing import Any
from uuid import UUID, uuid4

import httpx

from config import Settings
from session_delivery_gate import SessionDeliveryGate
from durable_queue import DurableQueue, QueueItem
from models import FusionResult, HardwareStatus, SessionContext


logger = logging.getLogger(__name__)


class BackendInventorySnapshot(dict):
    """Keep the existing shelf/count mapping while carrying optional metadata."""

    def __init__(self, counts: dict, weight_calibration: dict) -> None:
        super().__init__(counts)
        self.weight_calibration = weight_calibration


class BackendClient:
    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        queue: DurableQueue | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or httpx.Client(
            base_url=f"{settings.backend_base_url.rstrip('/')}/api/v1",
            timeout=settings.http_timeout_seconds,
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=4, keepalive_expiry=60.0),
        )
        self._owns_client = client is None
        # Control-plane GET/ACK must not wait behind telemetry/checkout HTTP.
        # Injected clients keep the existing test/adapter transport contract.
        self._control_client = None if client is not None else httpx.Client(
            base_url=f"{settings.backend_base_url.rstrip('/')}/api/v1",
            timeout=settings.http_timeout_seconds,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        )
        self._queue = queue or DurableQueue(settings.queue_db_path)
        self._resolved_cabinet_id = settings.cabinet_id
        self._wake_sync = None
        self._session_reset_lock = SessionDeliveryGate()
        self._reset_observed_lock = threading.Lock()
        self._reset_observed: dict[str, str] = {}
        self._reset_control_wake = threading.Event()
        self._settlement_lock = threading.Lock()
        self._settlement_inflight: set[str] = set()
        self._settlement_last_poll: dict[str, float] = {}

    def set_sync_waker(self, callback) -> None:
        self._wake_sync = callback

    def recover_outbox(self) -> None:
        self._queue.recover_inflight()

    def close(self) -> None:
        if self._control_client is not None:
            self._control_client.close()
        if self._owns_client:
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

    def get_pending_unlock(self) -> SessionContext | None:
        """
        Static QR flow: Pi polling backend mỗi ~2s để check có session AUTHORIZED nào
        đang chờ unlock không. Nếu có, Pi sẽ gửi UNLOCK qua UART cho ESP32.
        """
        data = self._request("GET", "/device/pending-unlock")
        if not data:
            return None

        self._resolved_cabinet_id = data.get("cabinet_id") or self._resolved_cabinet_id
        return SessionContext(
            session_id=data["session_id"],
            session_code=data["session_code"],
            cabinet_id=data["cabinet_id"],
            cabinet_code=data.get("cabinet_code") or self._settings.cabinet_code,
            qr_token=None,
            status="authorized",
        )

    def get_active_session(self) -> SessionContext | None:
        """Recover the cabinet session after the gateway process restarts."""
        data = self._request("GET", "/device/current-session")
        if not data:
            return None

        self._resolved_cabinet_id = data.get("cabinet_id") or self._resolved_cabinet_id
        return SessionContext(
            session_id=data["session_id"],
            session_code=data["session_code"],
            cabinet_id=data["cabinet_id"],
            cabinet_code=data.get("cabinet_code") or self._settings.cabinet_code,
            qr_token=None,
            status=data["status"],
        )

    def request_shelf_inventory(
        self, shelf_skus: dict[str, tuple[str, ...]],
    ) -> Future[dict[str, dict[str, int]] | None]:
        """Fetch current stock asynchronously, scoped to the active shelf SKUs."""
        future: Future = Future()
        def fetch() -> None:
            try:
                future.set_result(self.get_shelf_inventory(shelf_skus))
            except Exception as exc:
                future.set_exception(exc)
        threading.Thread(target=fetch, name="baseline-backend-inventory", daemon=True).start()
        return future

    def get_shelf_inventory(self, shelf_skus: dict[str, tuple[str, ...]]) -> dict | None:
        requested_skus = {sku for skus in shelf_skus.values() for sku in skus}
        query = urlencode([("sku", sku) for sku in sorted(requested_skus)]
                          + [("include_weight_calibration", "true")])
        data = self._request("GET", f"/device/inventory?{query}")
        if not data or not isinstance(data.get("items"), list):
            return None
        quantities = {}
        calibration = {}
        for item in data["items"]:
            if not isinstance(item, dict):
                return None
            sku, quantity = item.get("sku"), item.get("quantity")
            if (
                not isinstance(sku, str) or sku in quantities
                or type(quantity) is not int or quantity < 0
            ):
                return None
            quantities[sku] = quantity
            if sku in requested_skus and item.get("weight_calibration") is not None:
                calibration[sku] = item["weight_calibration"]
        # A missing SKU is an unknown inventory, never an inferred zero stock.
        if not requested_skus.issubset(quantities):
            logger.warning("Backend inventory missing configured SKUs: %s", sorted(requested_skus - quantities.keys()))
            return None
        return BackendInventorySnapshot(
            {shelf: {sku: quantities[sku] for sku in skus} for shelf, skus in shelf_skus.items()}, calibration)

    def resolve_cabinet_id(self) -> str | None:
        if self._resolved_cabinet_id:
            return self._resolved_cabinet_id

        data = self._request("GET", "/device/cabinet")
        if not data:
            return None
        self._resolved_cabinet_id = data["id"]
        return self._resolved_cabinet_id

    def send_device_event(
        self,
        *,
        event_type: str,
        session_id: str | None,
        payload_json: dict[str, Any] | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        event_id: str | None = None,
    ) -> bool:
        cabinet_id = self.resolve_cabinet_id()
        if not cabinet_id:
            logger.warning("Cannot send device event without resolved cabinet_id")
            return False

        resolved_correlation_id = correlation_id or self._new_correlation_id("device-event", session_id)
        payload = {
            "cabinet_id": cabinet_id,
            "session_id": session_id,
            "device_type": "raspberry_pi",
            "device_code": self._settings.device_code,
            "event_type": event_type,
            "correlation_id": resolved_correlation_id,
            "payload_json": self._with_queue_metadata(payload_json or {}, correlation_id=resolved_correlation_id),
        }
        return self._queue_request(
            item_type=f"device_event:{event_type}",
            endpoint="/device-events",
            payload=payload,
            session_id=session_id,
            cabinet_id=cabinet_id,
            correlation_id=resolved_correlation_id,
            idempotency_key=idempotency_key,
            event_id=event_id,
            send_immediately=not self._settings.background_sync_enabled,
        ).queued

    def send_product_event(self, *, session_id: str, result: FusionResult) -> bool:
        if result.status.value != "CONFIRMED":
            return False
        return self.send_device_event(
            event_type="product_interaction",
            session_id=session_id,
            payload_json=result.to_dict(),
            correlation_id=result.event_id,
            idempotency_key=f"product-event:{result.event_id}",
            event_id=result.event_id,
        )

    def persist_product_outbox(self, connection, session_id: str, result: FusionResult) -> None:
        """Called inside the ledger transaction, only for a shared SQLite file."""
        if result.status.value != "CONFIRMED":
            raise ValueError("Only CONFIRMED events may enter the commerce outbox")
        if self._resolved_cabinet_id is None:
            raise RuntimeError("Resolve cabinet before committing product events")
        body = result.to_dict()
        body["interaction_sequence"] = connection.execute(
            "SELECT COUNT(*) FROM fusion_event_ledger WHERE session_id=? AND status='CONFIRMED'", (session_id,)
        ).fetchone()[0]
        evidence = dict(body.get("evidence") or {})
        trace = dict(evidence.get("latency_trace") or {})
        trace["outbox_queued_at_unix_ms"] = time.time() * 1000
        trace["outbox_queued_at_monotonic_ms"] = time.monotonic() * 1000
        evidence["latency_trace"] = trace
        body["evidence"] = evidence
        key = f"product-event:{result.event_id}"
        self._queue.enqueue(
            connection=connection, item_type="device_event:product_interaction", endpoint="/device-events",
            event_id=result.event_id, correlation_id=result.event_id, idempotency_key=key,
            session_id=session_id, device_id=self._settings.device_code, cabinet_id=self._resolved_cabinet_id,
            headers={"Idempotency-Key": key, "X-Correlation-ID": result.event_id},
            payload={"cabinet_id": self._resolved_cabinet_id, "session_id": session_id,
                     "device_type": "raspberry_pi", "device_code": self._settings.device_code,
                     "event_type": "product_interaction", "correlation_id": result.event_id,
                     "payload_json": self._with_queue_metadata(body, correlation_id=result.event_id)},
            max_attempts=self._settings.queue_max_attempts,
        )

    def wake_outbox(self) -> None:
        if self._wake_sync is not None:
            self._wake_sync()

    def persist_session_final_outbox(self, connection, session_id: str, payload: dict) -> None:
        self._queue.enqueue(connection=connection, item_type="session:session_final",
            endpoint=f"/sessions/{session_id}/session-final", payload=payload,
            session_id=session_id, device_id=self._settings.device_code, cabinet_id=self._resolved_cabinet_id,
            event_id=payload["final_event_id"], idempotency_key=payload["final_event_id"],
            correlation_id=payload["final_event_id"], headers={"Idempotency-Key": payload["final_event_id"]},
            max_attempts=None)

    def session_final_ack(self, session_id: str) -> dict | None:
        item = self._queue.get_latest_by_idempotency_key(f"{session_id}:final")
        ack = item.ack_response if item and item.status == "sent" else None
        if ack and ack.get("ack_state") in {"PAYMENT_FAILED", "PAYMENT_REQUIRED"}:
            # Network work stays off the UART polling thread. SENT outbox rows
            # remain durable; their immutable payload is never reconciled again.
            with self._settlement_lock:
                if (session_id not in self._settlement_inflight
                        and time.monotonic() - self._settlement_last_poll.get(session_id, 0) >= 1):
                    self._settlement_inflight.add(session_id)
                    self._settlement_last_poll[session_id] = time.monotonic()
                    threading.Thread(target=self._refresh_settlement, args=(session_id, item.id), daemon=True,
                        name="settlement-recovery").start()
        return ack

    def _refresh_settlement(self, session_id: str, item_id: int) -> None:
        try:
            ack = self._request("GET", f"/sessions/{session_id}/session-final")
            if (ack and ack.get("session_id") == session_id
                    and ack.get("final_event_id") == f"{session_id}:final"):
                if ack.get("ack_state") == "COMPLETED":
                    self._queue.mark_sent(item_id, status_code=200, response_json=ack)
                elif (ack.get("ack_state") == "RETRYABLE_FAILURE"
                      or (ack.get("settlement_retryable") is True
                          and ack.get("ack_state") in {"PAYMENT_REQUIRED", "PAYMENT_FAILED"})):
                    # Replay the same durable final for an explicitly recoverable
                    # failure/settlement, never reconcile a second cart.
                    self._queue.mark_failed(item_id, error="recoverable_verified_settlement", retry_delay_seconds=0)
                    if self._wake_sync is not None:
                        self._wake_sync()
        except Exception:
            logger.exception("Settlement recovery failed | session=%s", session_id)
        finally:
            with self._settlement_lock:
                self._settlement_inflight.discard(session_id)

    def send_hardware_status(self, status: HardwareStatus) -> bool:
        payload = status.to_hardware_status_payload()
        result = self._queue_request(
            item_type="telemetry:hardware_status",
            endpoint="/device-telemetry/hardware-status",
            payload=payload,
            session_id=payload.get("session_id"),
            cabinet_id=status.cabinet_id or self._resolved_cabinet_id,
            correlation_id=self._new_correlation_id("hardware-status", payload.get("session_id")),
        )
        return result.queued

    def send_weight_telemetry(self, status: HardwareStatus) -> bool:
        payload = status.to_weight_payload()
        result = self._queue_request(
            item_type="telemetry:weight",
            endpoint="/device-telemetry/weight",
            payload=payload,
            session_id=payload.get("session_id"),
            cabinet_id=status.cabinet_id or self._resolved_cabinet_id,
            correlation_id=self._new_correlation_id("weight", payload.get("session_id")),
        )
        return result.queued

    def send_temp_cart_snapshot(
        self,
        *,
        session_id: str,
        payload: dict[str, Any],
    ) -> bool:
        result = self._queue_request(
            item_type="telemetry:temp_cart",
            endpoint="/device-telemetry/temp-cart",
            payload=payload,
            session_id=session_id,
            cabinet_id=self._resolved_cabinet_id,
            correlation_id=self._new_correlation_id("temp-cart", session_id),
            idempotency_key=f"temp-cart:{session_id}:{payload.get('snapshot_version')}",
        )
        return result.queued

    def finalize_cart(
        self,
        *,
        session_id: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        result = self._queue_request(
            item_type="session:finalize_cart",
            endpoint=f"/sessions/{session_id}/finalize-cart",
            payload=payload,
            session_id=session_id,
            cabinet_id=self._resolved_cabinet_id,
            correlation_id=self._new_correlation_id("finalize-cart", session_id),
            idempotency_key=idempotency_key,
            dedupe_by_idempotency=True,
        )
        return result.response_json

    def send_sync_result(
        self,
        *,
        status: str,
        message: str | None,
        baseline_weight_g: float | None = None,
        session_id: str | None = None,
        details_json: dict[str, Any] | None = None,
    ) -> bool:
        data = self._request(
            "POST",
            "/device-telemetry/sync-result",
            json={
                "session_id": session_id,
                "operation_type": "weight_sync",
                "status": status,
                "message": message,
                "baseline_weight_g": baseline_weight_g,
                "details_json": details_json,
            },
            allow_404=True,
        )
        return data is not None

    def sync_pending_queue(self, *, limit: int | None = None, lane: str | None = None) -> int:
        sent = 0
        for item in self._queue.list_due(limit=limit or self._settings.queue_sync_batch_size, lane=lane):
            if self._send_queue_item(item):
                sent += 1
        return sent

    def is_session_reset(self, session_id):
        return self._queue.session_reset_blocked(session_id)

    def observe_session_reset(self, session_id, operation_id):
        """Pause delivery, not cleanup/ACK. Only a verified command can reset."""
        session_id, operation_id = str(UUID(str(session_id))), str(UUID(str(operation_id)))
        with self._reset_observed_lock:
            previous = self._reset_observed.get(session_id)
            if previous and previous != operation_id:
                raise ValueError('Conflicting reset operation for session')
            self._reset_observed[session_id] = operation_id
        if previous is None:
            logger.warning('ADMIN_RESET_OBSERVED operation=%s session=%s; pausing old-session delivery', operation_id, session_id)
            self._reset_control_wake.set()

    def reset_requested(self, session_id):
        if session_id is None:
            return False
        try:
            session_id = str(UUID(str(session_id)))
        except ValueError:
            return False
        with self._reset_observed_lock:
            return session_id in self._reset_observed

    def get_reset_commands(self):
        response = self._request("GET", "/device/reset-commands", control=True)
        if response is None:
            logger.warning('ADMIN_RESET_POLL_UNAVAILABLE; check Backend URL, device auth and reset API deployment')
            return []
        commands = response.get('commands')
        if not isinstance(commands, list):
            logger.error('ADMIN_RESET_POLL_INVALID invalid command envelope')
            return []
        return commands

    def acknowledge_reset(self, operation_id, payload):
        return self._request("POST", f"/device/reset-commands/{operation_id}/ack", json=payload, control=True)

    def _queue_request(self, **kwargs):
        with self._session_reset_lock.delivery():
            session_id = kwargs.get("session_id") or kwargs.get("payload", {}).get("session_id")
            if self.reset_requested(session_id) or self.is_session_reset(session_id):
                return _QueueRequestResult(queued=False, response_json=None)
            return self._queue_request_unfenced(**kwargs)

    def _queue_request_unfenced(
        self,
        *,
        item_type: str,
        endpoint: str,
        payload: dict[str, Any],
        session_id: str | None = None,
        cabinet_id: str | None = None,
        correlation_id: str | None = None,
        idempotency_key: str | None = None,
        dedupe_by_idempotency: bool = True,
        event_id: str | None = None,
        send_immediately: bool | None = None,
    ) -> "_QueueRequestResult":
        resolved_correlation_id = correlation_id or self._new_correlation_id(item_type, session_id)
        resolved_idempotency_key = idempotency_key or f"{item_type}:{resolved_correlation_id}"

        existing = self._queue.get_latest_by_idempotency_key(resolved_idempotency_key) if dedupe_by_idempotency else None
        if existing and existing.status in {"sent", "failed", "dead_letter", "superseded", "inflight"}:
            return _QueueRequestResult(queued=True, response_json=existing.ack_response if existing.status == "sent" else None)

        if existing is None and item_type == "device_event:product_interaction":
            body = dict(payload.get("payload_json") or {})
            evidence = dict(body.get("evidence") or {})
            trace = dict(evidence.get("latency_trace") or {})
            trace["outbox_queued_at_unix_ms"] = time.time() * 1000
            trace["outbox_queued_at_monotonic_ms"] = time.monotonic() * 1000
            evidence["latency_trace"] = trace
            body["evidence"] = evidence
            payload = {**payload, "payload_json": body}
            logger.info("LATENCY_STAGE onset=%s event=%s stage=outbox_queued at_ms=%.3f monotonic_ms=%.3f", body.get("onset_id"), event_id, trace["outbox_queued_at_unix_ms"], trace["outbox_queued_at_monotonic_ms"])

        item = existing if existing and existing.status == "pending" else self._queue.enqueue(
            item_type=item_type,
            endpoint=endpoint,
            payload=payload,
            headers={
                "Idempotency-Key": resolved_idempotency_key,
                "X-Correlation-ID": resolved_correlation_id,
            },
            session_id=session_id,
            device_id=self._settings.device_code,
            cabinet_id=cabinet_id,
            correlation_id=resolved_correlation_id,
            idempotency_key=resolved_idempotency_key,
            max_attempts=self._settings.queue_max_attempts,
            event_id=event_id,
        )
        if self._wake_sync is not None:
            self._wake_sync()

        should_send = (
            not self._settings.background_sync_enabled
            if send_immediately is None
            else send_immediately
        )
        sent = self._send_queue_item(item) if should_send else False
        refreshed = self._queue.get_by_id(item.id)
        return _QueueRequestResult(
            queued=True,
            response_json=refreshed.ack_response if sent else None,
        )

    def _send_queue_item(self, item: QueueItem) -> bool:
        with self._session_reset_lock.delivery():
            session_id = item.session_id or item.payload.get("session_id")
            if self.reset_requested(session_id) or self.is_session_reset(session_id):
                return False
            return self._send_queue_item_unfenced(item)

    def _send_queue_item_unfenced(self, item: QueueItem) -> bool:
        if item.item_type == "device_event:checkout_started" and self._queue.has_unacknowledged_open_before(item):
            return False
        if (item.priority == 0 or item.item_type in {
            "device_event:product_interaction", "telemetry:temp_cart",
            "device_event:door_closed", "device_event:cart_ready", "session:finalize_cart",
        }) and self._queue.has_unacknowledged_product_before(item):
            logger.debug("Bundle delivery waits for earlier product evidence | item=%s session=%s", item.id, item.session_id)
            return False
        if not self._queue.claim(item.id):
            return False
        request_headers = self._device_headers()
        request_headers.update(item.headers)
        request_headers.update(self._queue.commit_receipt(item.event_id))
        request_headers["X-Pi-HTTP-Send-Started-Ms"] = str(time.time() * 1000)
        request_headers["X-Pi-Outbox-Queued-Ms"] = str(item.created_at.timestamp() * 1000)
        logger.info("LATENCY_STAGE onset=%s event=%s stage=http_send_started at_ms=%s monotonic_ms=%.3f priority=P%d attempt=%d",
                    (item.payload.get("payload_json") or {}).get("onset_id"), item.event_id,
                    request_headers["X-Pi-HTTP-Send-Started-Ms"], time.monotonic() * 1000, item.priority, item.attempt_count + 1)
        if item.item_type == "session:session_final":
            import json
            logger.info("CHECKOUT_RECORD %s", json.dumps({**(item.payload.get("trace") or {}),
                "session_id": item.session_id, "final_event_id": item.event_id,
                "final_http_send_started_at_unix_ms": float(request_headers["X-Pi-HTTP-Send-Started-Ms"]),
                "final_http_send_started_at_monotonic_ms": time.monotonic() * 1000}))
        elif item.item_type == "device_event:checkout_started":
            import json
            logger.info("CHECKOUT_RECORD %s", json.dumps({**((item.payload.get("payload_json") or {}).get("trace") or {}),
                "session_id": item.session_id,
                "checkout_started_sent_at_unix_ms": float(request_headers["X-Pi-HTTP-Send-Started-Ms"]),
                "checkout_started_sent_at_monotonic_ms": time.monotonic() * 1000}))
        try:
            response = self._client.request(
                method=item.method,
                url=item.endpoint,
                json=item.payload,
                headers=request_headers,
            )
        except httpx.RequestError as exc:
            self._queue.mark_failed(
                item.id,
                error=str(exc),
                retry_delay_seconds=self._retry_delay(item),
            )
            logger.warning(
                "Queued backend request failed | item_id=%s | endpoint=%s | correlation_id=%s | error=%s",
                item.id,
                item.endpoint,
                item.correlation_id,
                exc,
            )
            return False

        if response.is_success:
            response_json = _safe_json(response)
            if item.item_type == "session:session_final" and response_json.get("ack_state") in {"AWAITING_EVENTS", "RETRYABLE_FAILURE"}:
                self._queue.mark_failed(item.id, error=response_json["ack_state"], retry_delay_seconds=self._retry_delay(item))
                return False
            self._queue.mark_sent(item.id, status_code=response.status_code, response_json=response_json)
            if item.item_type in {"device_event:checkout_started", "device_event:unlock_sent", "device_event:door_opened"}:
                self.wake_outbox()
            logger.info(
                "Queued backend request acknowledged | item_id=%s | endpoint=%s | correlation_id=%s",
                item.id,
                item.endpoint,
                item.correlation_id,
            )
            return True

        error = f"HTTP {response.status_code}: {response.text[:300]}"
        error_body = _safe_json(response).get('error') or {}
        if response.status_code == 409 and isinstance(error_body, dict) and error_body.get('code') == 'SESSION_RESET':
            details = error_body.get('details') or {}
            try:
                self.observe_session_reset(item.session_id or item.payload.get('session_id'), details.get('operation_id'))
            except (ValueError, TypeError, AttributeError):
                logger.error('ADMIN_RESET_SIGNAL_INVALID event=%s session=%s', item.event_id, item.session_id)
        # A genuinely in-flight idempotency request is transient, not a stale
        # shopping-session conflict. Never infer this from arbitrary 409s.
        processing = response.status_code == 409 and "already being processed" in str(_safe_json(response).get("detail", ""))
        if response.status_code >= 500 or response.status_code in {408, 429} or processing:
            delay = self._retry_delay(item)
            try:
                delay = max(delay, min(60.0, float(response.headers.get("Retry-After", "0"))))
            except ValueError:
                pass
            self._queue.mark_failed(item.id, error=error, retry_delay_seconds=delay)
        else:
            self._queue.quarantine(item.id, status_code=response.status_code,
                                   error=error, response_json=_safe_json(response))
            logger.error("OUTBOX_DEAD_LETTER event=%s session=%s status=%s reason=%s",
                         item.event_id, item.session_id, response.status_code, error)
        logger.warning(
            "Queued backend request rejected | item_id=%s | endpoint=%s | status=%d | body=%s",
            item.id,
            item.endpoint,
            response.status_code,
            response.text[:300],
        )
        return False

    def _retry_delay(self, item: QueueItem) -> float:
        base = min(0.25, max(0.0, self._settings.queue_retry_delay_seconds))
        return min(5.0, base * 2 ** min(item.attempt_count, 8))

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
        control: bool = False,
    ) -> dict[str, Any] | None:
        request_headers = {}
        if include_device_auth:
            request_headers.update(self._device_headers())
        if headers:
            request_headers.update(headers)

        for attempt in range(self._settings.http_retry_count + 1):
            try:
                http_client = self._control_client if control and self._control_client is not None else self._client
                response = http_client.request(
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

    def _new_correlation_id(self, item_type: str, session_id: str | None) -> str:
        scope = session_id or self._settings.cabinet_code
        return f"{self._settings.device_code}:{item_type}:{scope}:{uuid4().hex}"

    @staticmethod
    def _with_queue_metadata(payload: dict[str, Any], *, correlation_id: str) -> dict[str, Any]:
        enriched = dict(payload)
        enriched.setdefault("correlation_id", correlation_id)
        return enriched


class _QueueRequestResult:
    def __init__(self, *, queued: bool, response_json: dict[str, Any] | None) -> None:
        self.queued = queued
        self.response_json = response_json


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
