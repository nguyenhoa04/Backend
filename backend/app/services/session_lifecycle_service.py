import logging
from datetime import datetime, timezone
from uuid import UUID

from anyio import from_thread
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.order import OrderPaymentStatus
from app.models.payment_attempt import PaymentAttemptStatus
from app.repositories.order_repository import OrderRepository
from app.repositories.payment_attempt_repository import PaymentAttemptRepository
from app.repositories.session_repository import SessionRepository
from app.models.session_cart import SessionCart
from app.models.session_finalization import SessionFinalization
from app.schemas.session_lifecycle import SessionLifecycleResponse
from app.services.session_cart_realtime import session_cart_realtime
from app.services.settlement_receipt_service import SettlementReceiptService


logger = logging.getLogger(__name__)


class SessionLifecycleService:
    """Project lifecycle progress from existing durable business records.

    Progress is separate from the session state machine: checking a cart never
    creates an order, and processing a payment never implies it succeeded.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, session_id: UUID, *, phase: str | None = None) -> SessionLifecycleResponse:
        # Publishing occurs at commit/read boundaries. Do not let identity-map
        # objects loaded before a concurrent payment hide its committed result.
        self.db.expire_all()
        session = SessionRepository(self.db).get_by_id(session_id)
        if session is None:
            raise NotFoundError("Shopping session not found.")
        order = OrderRepository(self.db).get_by_session_id(session_id)
        status = session.status.value
        failure_code = failure_reason = None
        if order is not None and order.payment_status != OrderPaymentStatus.PAID:
            attempts = PaymentAttemptRepository(self.db).list_by_order_id(order.id)
            latest = attempts[0] if attempts else None
            if phase == "payment_processing" or (latest and latest.status == PaymentAttemptStatus.PROCESSING):
                status = "payment_processing"
            elif latest and latest.status == PaymentAttemptStatus.FAILED:
                status = "payment_failed"
                failure_code, failure_reason = latest.failure_code, latest.failure_message
        elif order is None and status in {"shopping", "unlocked", "pending_checkout"}:
            telemetry = self.db.scalar(select(DeviceTelemetryRaw).where(
                DeviceTelemetryRaw.session_id == session_id,
                DeviceTelemetryRaw.sensor_type == "hardware_status",
                DeviceTelemetryRaw.payload_json["sync_state"].as_string().in_(
                    ["finalizing", "final_vision_pending", "review_required"]
                ),
            ).order_by(DeviceTelemetryRaw.received_at_backend.desc()).limit(1))
            hardware = telemetry.payload_json if telemetry else {}
            if hardware and (status != "pending_checkout" or hardware.get("sync_state") == "review_required"):
                status = "finalizing"
                if hardware.get("sync_state") == "review_required":
                    failure_code = "unresolved_physical_events"
                    failure_reason = hardware.get("sync_message")
        final = self.db.get(SessionFinalization, session_id)
        if (final and not failure_code and (order is None or order.payment_status != OrderPaymentStatus.PAID)
                and final.status in {"REVIEW_REQUIRED", "PAYMENT_FAILED", "AWAITING_EVENTS"}):
            failure_code = final.status.lower()
            failure_reason = (final.response_json or {}).get("reason")
        projection = SettlementReceiptService(self.db).get(session_id)
        session, order = projection.session, projection.order
        projected_status = session.checkout_state or status
        if projection.settled:
            failure_code = failure_reason = None
            projected_status = "completed"
        if projection.review:
            projected_status = "review_required"
        from app.models.session_reset import SessionReset
        if self.db.scalar(select(SessionReset.id).where(SessionReset.session_id == session_id)) is not None:
            projected_status = session.status.value
            failure_code = "SESSION_RESET"
            failure_reason = "Phiên đang được quản trị viên hủy và đặt lại." if projected_status == "reset_pending" else "Phiên đã được quản trị viên hủy."
        return SessionLifecycleResponse(
            session_id=session_id, status=projected_status, session_status=session.status.value,
            order_id=order.id if order else None, order_code=order.order_code if order else None,
            final_amount=order.final_amount if order else session.total_amount,
            payment_status=order.payment_status.value if order else None,
            **projection.fields,
            failure_code=failure_code, failure_reason=failure_reason,
            updated_at=datetime.now(timezone.utc), session=session, order=order,
            lifecycle_version=session.checkout_version or None,
            wallet_balance=projection.wallet.balance if projection.wallet else None,
            cart_version=(cart.cart_version if (cart := self.db.scalar(select(SessionCart).where(SessionCart.session_id == session_id))) else 0),
        )

    def publish_from_thread(self, session_id: UUID, phase: str | None = None, trace: dict | None = None) -> None:
        # Called from FastAPI's sync request worker. Never let a broken socket
        # undo or retry a committed order/payment transaction.
        try:
            snapshot = self.get(session_id, phase=phase)
            snapshot.trace = trace
            from_thread.run(session_cart_realtime.broadcast_lifecycle, snapshot)
        except Exception:
            logger.exception("SESSION_STATUS_BROADCAST failed session=%s", session_id)
