"""Gateway reset coordination. HTTP workers never mutate sensor/session state."""
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from backend_client import BackendClient
from session_reset_store import SessionResetStore

logger = logging.getLogger(__name__)
RESET_POLL_SECONDS = 0.5
RESET_RETRY_SECONDS = 2.0
STATUS_RESPONSE_GRACE_SECONDS = 1.0


class AdminSessionResetMixin:
    def _initialize_admin_reset(self):
        self._admin_reset_lock = threading.Lock()
        self._admin_reset_inflight = False
        self._admin_reset_result = None
        self._admin_reset_command = None
        self._admin_reset_next_poll = 0.0
        self._admin_reset_status_requested = None
        self._last_physical_status_monotonic = 0.0
        self._last_physical_status_unix = None
        self._admin_reset_cleanup_receipt = None
        self._admin_reset_cutoff = 0.0
        self._reset_physical_session = None
        self._admin_reset_wait_log = None
        logger.info('ADMIN_RESET_CAPABILITY protocol=1 polling=enabled physical_status=required')

    def _admin_reset_waiting(self):
        if getattr(self, '_admin_reset_command', None) is not None:
            return True
        backend = getattr(self, '_backend', None)
        return bool(isinstance(backend, BackendClient) and self.session
                    and backend.reset_requested(self.session.session_id))

    def _admin_reset_network(self, command=None, acknowledgement=None):
        try:
            if command is None:
                result = ("commands", self._backend.get_reset_commands())
            else:
                logger.info('ADMIN_RESET_ACK_SENT operation=%s session=%s outcome=%s',
                            command['operation_id'], command['session_id'], acknowledgement['outcome'])
                result = ("ack", self._backend.acknowledge_reset(command["operation_id"], acknowledgement))
                body = result[1]
                if not body or body.get('state') != 'COMPLETED':
                    logger.warning('ADMIN_RESET_ACK_PENDING operation=%s session=%s state=%s',
                                   command['operation_id'], command['session_id'], body.get('state') if body else 'NO_RESPONSE')
        except Exception:
            logger.exception("ADMIN_RESET network request failed")
            result = ("ack", None) if command else ("commands", [])
        with self._admin_reset_lock:
            self._admin_reset_result = result
            self._admin_reset_inflight = False

    def _launch_reset_network(self, command=None, acknowledgement=None):
        with self._admin_reset_lock:
            if self._admin_reset_inflight:
                return
            self._admin_reset_inflight = True
        threading.Thread(target=self._admin_reset_network, args=(command, acknowledgement),
                         name="admin-session-reset", daemon=True).start()

    def _poll_admin_reset(self):
        if not isinstance(getattr(self, "_backend", None), BackendClient):
            return False  # Legacy/test adapters retain their existing protocol.
        with self._admin_reset_lock:
            result = self._admin_reset_result
            self._admin_reset_result = None
            inflight = self._admin_reset_inflight
        now = time.monotonic()
        if self._backend._reset_control_wake.is_set():
            self._backend._reset_control_wake.clear()
            self._admin_reset_next_poll = 0.0
        if result:
            kind, body = result
            if kind == "commands" and body and self._admin_reset_command is None:
                try:
                    command = body[0]
                    UUID(command["operation_id"])
                    UUID(command["session_id"])
                    actual = command.get('cabinet_id')
                    expected = self._backend._resolved_cabinet_id
                    try:
                        same_cabinet = UUID(str(actual)) == UUID(str(expected))
                    except ValueError:
                        same_cabinet = actual is not None and actual == expected
                    if (command.get("type") != "CANCEL_RESET_SESSION"
                            or not same_cabinet):
                        raise ValueError("Reset command cabinet mismatch")
                    self._backend.observe_session_reset(command['session_id'], command['operation_id'])
                except (KeyError, TypeError, ValueError):
                    logger.error("ADMIN_RESET rejected malformed/cross-cabinet command")
                else:
                    self._admin_reset_command = command
                    logger.info('ADMIN_RESET_COMMAND_RECEIVED operation=%s session=%s cabinet=%s',
                                command['operation_id'], command['session_id'], command['cabinet_id'])
                    self._admin_reset_cleanup_receipt = None
                    self._admin_reset_status_requested = now
                    self._admin_reset_next_poll = 0.0
                    self.request_status()  # Read-only real physical observation.
                    return True  # Let the polling thread receive that STATUS first.
            elif kind == "ack":
                if (body and self._admin_reset_command
                        and body.get("state") == "COMPLETED"
                        and body.get("operation_id") == self._admin_reset_command["operation_id"]
                        and body.get("session_id") == self._admin_reset_command["session_id"]):
                    logger.info('ADMIN_RESET_ACK_ACCEPTED operation=%s session=%s state=COMPLETED',
                                body['operation_id'], body['session_id'])
                    self._admin_reset_command = None
                    self._admin_reset_cleanup_receipt = None
                    self._backend._session_reset_lock.cancel_pending_reset()
                    self._admin_reset_status_requested = None
                else:
                    # ACK may be lost or stale. Fetch a new physical status and
                    # retry the SAME operation, never infer backend completion.
                    self._admin_reset_status_requested = now
                    self.request_status()
                self._admin_reset_next_poll = now + RESET_RETRY_SECONDS
        command = self._admin_reset_command
        if command is None:
            if not inflight and now >= self._admin_reset_next_poll:
                self._admin_reset_next_poll = now + RESET_POLL_SECONDS
                self._launch_reset_network()
            return self._admin_reset_waiting()
        if inflight or now < self._admin_reset_next_poll:
            return True
        requested = self._admin_reset_status_requested
        if (requested is not None and self._last_physical_status_monotonic < requested
                and now - requested < STATUS_RESPONSE_GRACE_SECONDS):
            return True  # Await the requested real STATUS, without a premature failure ACK.
        fresh = (requested is not None and self._last_physical_status_monotonic >= requested
                 and now - self._last_physical_status_monotonic <= 5
                 and self._hardware.is_online
                 and self._hardware.door_state == "closed" and self._hardware.lock_state == "locked"
                 and self._hardware.relay_state not in {"on", "unlocked"}
                 and self._reset_physical_session in {None, "idle"})
        acknowledgement = {"session_id": command["session_id"], "outcome": "RETRYABLE_FAILURE",
                           "error": "Fresh physical CLOSED/LOCKED confirmation required"}
        if self.session and self.session.session_id != command["session_id"]:
            acknowledgement["error"] = "Different active session; reset refused"
        elif fresh:
            try:
                if self._admin_reset_cleanup_receipt is None:
                    # Drain HTTP without blocking the UART owner while it waits.
                    gate = self._backend._session_reset_lock
                    if not gate.try_reset():
                        self._admin_reset_next_poll = now + .05
                        return True
                    try:
                        processor = self._edge_event_processor
                        ledger_path = processor.ledger.db_path if processor else self._settings.event_ledger_db_path
                        if processor is None and not Path(ledger_path).is_file():
                            ledger_path = self._backend._queue.db_path
                        store = SessionResetStore(self._backend._queue.db_path, ledger_path)
                        self._admin_reset_cleanup_receipt = store.cleanup(command["operation_id"], command["session_id"])
                        self._clear_reset_session_memory(command["session_id"])
                        logger.info('ADMIN_RESET_CLEANUP_COMPLETED operation=%s session=%s stores=%s',
                                    command['operation_id'], command['session_id'], self._admin_reset_cleanup_receipt['stores'])
                    finally:
                        gate.__exit__(None, None, None)
                    # Re-observe physical CLOSED/LOCKED AFTER local cleanup and
                    # HTTP quiescence. Never ACK using a pre-cleanup cached read.
                    self._admin_reset_status_requested = time.monotonic()
                    self._admin_reset_next_poll = 0
                    self.request_status()
                    return True
                receipt = self._admin_reset_cleanup_receipt
                acknowledgement = {"session_id": command["session_id"], "outcome": "COMPLETED",
                    "door_state": self._hardware.door_state, "lock_state": self._hardware.lock_state,
                    "is_online": self._hardware.is_online, "observed_at": self._last_physical_status_unix,
                    "active_session_id": self.session.session_id if self.session else None,
                    "cleanup_receipt": receipt}
            except Exception:
                logger.exception("ADMIN_RESET cleanup incomplete; preserve fence and retry")
                self._admin_reset_cleanup_receipt = None
                self._backend._session_reset_lock.cancel_pending_reset()
                acknowledgement["error"] = "Local cleanup incomplete; retry required"
        if not fresh:
            self._backend._session_reset_lock.cancel_pending_reset()
        wait_log = (acknowledgement['outcome'], acknowledgement.get('error'))
        if acknowledgement['outcome'] != 'COMPLETED' and wait_log != self._admin_reset_wait_log:
            logger.warning('ADMIN_RESET_WAITING operation=%s session=%s reason=%s door=%s lock=%s relay=%s firmware_session=%s',
                           command['operation_id'], command['session_id'], acknowledgement.get('error'),
                           self._hardware.door_state, self._hardware.lock_state, self._hardware.relay_state,
                           self._reset_physical_session)
        self._admin_reset_wait_log = wait_log
        self._admin_reset_next_poll = now + RESET_RETRY_SECONDS
        self._launch_reset_network(command, acknowledgement)
        return True

    def _observe_admin_reset_uart(self, message):
        if not self._admin_reset_waiting():
            return False
        # Observe real hardware, but never feed the cancelled session's fusion,
        # vision/checkout writers while its reset fence is active.
        if message.kind == "status":
            payload = message.payload
            if "door" in payload and "lock" in payload:
                self._hardware.door_state = payload["door"].lower()
                self._hardware.lock_state = payload["lock"].lower()
                if "relay" in payload:
                    self._hardware.relay_state = payload["relay"].lower()
                self._last_physical_status_monotonic = time.monotonic()
                self._last_physical_status_unix = datetime.now(timezone.utc).isoformat()
                self._reset_physical_session = payload["session"].lower() if "session" in payload else None
                self._admin_reset_next_poll = 0.0  # Evaluate fresh hardware on this polling turn.
        elif message.kind == "door":
            self._hardware.door_state = (message.text or "unknown").lower()
        elif message.kind == "lock":
            self._hardware.lock_state = (message.text or "unknown").lower()
        elif message.kind == "relay":
            self._hardware.relay_state = (message.text or "unknown").lower()
        elif message.kind == "error":
            self._last_physical_status_monotonic = 0.0
            self._last_physical_status_unix = None
        return True

    def _clear_reset_session_memory(self, session_id):
        if self.session and self.session.session_id != session_id:
            raise RuntimeError("Refusing to clear another active session")
        self._pending_baseline_unlock = None
        self._baseline_weight_prime = None
        self._baseline_retry_at = 0.0
        with self._pending_unlock_lock:
            pending = self._pending_unlock_result
            if pending and pending.session_id == session_id:
                self._pending_unlock_result = None
        if self._vision_candidate_store is not None:
            self._vision_candidate_store.drain()
        self._admin_reset_cutoff = time.monotonic()
        # Resume normal idle telemetry after Backend acknowledges the reset.
        # Legacy synchronous HTTP must never run on the reset/UART path.
        self._end_session_locally(publish_telemetry=False)
        if self._weight_event_detector is not None:
            self._weight_event_detector.reset({})
        self._latest_shelf_weights.clear()
        self._last_shelf_sample_monotonic.clear()
        self._last_weight_sample_monotonic = 0.0
        self._hardware.current_weight_g = None
        self._hardware.stable_weight_g = None
        self._hardware.baseline_weight_g = None
        self._hardware.is_weight_stable = False
        self._hardware.sync_state = "idle"
        self._hardware.sync_message = "Previous session reset by administrator"
        logger.info("ADMIN_RESET memory cleared session=%s; next session requires fresh shelf baselines", session_id)
