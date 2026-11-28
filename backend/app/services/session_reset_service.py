"""Administrative cancellation coordinated with a cabinet-bound gateway ACK.

No money/stock writes. Financial sessions require the existing reviewed
payment/refund workflow and cannot be reset or deleted here.
"""
from datetime import datetime, timezone
import logging
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, select, update

from app.core.config import settings
from app.core.exceptions import NotFoundError, UnlockValidationError
from app.models.cabinet import Cabinet
from app.models.debt import Debt
from app.models.device_event import DeviceEvent
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order
from app.models.session_cart import SessionCart, SessionCartItem
from app.models.session_cart_snapshot import SessionCartSnapshot
from app.models.session_finalization import SessionFinalization
from app.models.session_reset import SessionReset
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.wallet_transaction import WalletTransaction
from app.repositories.session_repository import ACTIVE_SESSION_STATUSES
from app.services.state_machine import transition_session
from app.services.transaction_lock import lock_row

logger = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc)


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def reject(code, message, **details):
    raise UnlockValidationError(code, message, 409, **details)


class SessionResetService:
    def __init__(self, db):
        self.db = db

    def operation(self, session_id):
        return self.db.scalar(select(SessionReset).where(SessionReset.session_id == session_id))

    def financial_records(self, session_id):
        return [name for name, model in (("orders", Order), ("debts", Debt),
            ("wallet_transactions", WalletTransaction), ("inventory_movements", InventoryMovement))
            if self.db.scalar(select(model.id).where(model.session_id == session_id).limit(1)) is not None]

    def _safe_hardware(self, payload, observed_at):
        age = (now() - utc(observed_at)).total_seconds() if observed_at else float("inf")
        if (age < -2 or age > settings.ADMIN_RESET_HARDWARE_MAX_AGE_SECONDS
                or payload.get("is_online") is not True
                or payload.get("door_state") != "closed" or payload.get("lock_state") != "locked"
                or payload.get("relay_state") in {"on", "unlocked"}):
            reject("RESET_HARDWARE_UNSAFE", "Cần xác nhận mới rằng cửa tủ đã đóng và khóa an toàn.", retriable=True)

    def _hardware_snapshot(self, session):
        row = self.db.scalar(select(DeviceTelemetryRaw).where(
            DeviceTelemetryRaw.cabinet_id == session.cabinet_id,
            DeviceTelemetryRaw.sensor_type == "hardware_status",
        ).order_by(DeviceTelemetryRaw.received_at_backend.desc(), DeviceTelemetryRaw.id.desc()).limit(1))
        if row is None:
            reject("RESET_HARDWARE_UNSAFE", "Chưa có dữ liệu cửa và khóa đáng tin cậy từ Pi.", retriable=True)
        self._safe_hardware(row.payload_json or {}, row.occurred_at_device)
        if (now() - utc(row.received_at_backend)).total_seconds() > settings.ADMIN_RESET_HARDWARE_MAX_AGE_SECONDS:
            reject("RESET_HARDWARE_UNSAFE", "Pi chưa gửi trạng thái cửa và khóa mới. Vui lòng thử lại.", retriable=True)
        # Outbox delivery can arrive out of order. An older CLOSED packet
        # received last must not hide a newer physical OPEN observation.
        observed = self._newest_hardware_observation(session.cabinet_id)
        if observed and observed.occurred_at_device and utc(observed.occurred_at_device) > utc(row.occurred_at_device):
            self._safe_hardware(observed.payload_json or {}, observed.occurred_at_device)
        return row

    def _newest_hardware_observation(self, cabinet_id):
        return self.db.scalar(select(DeviceTelemetryRaw).where(
            DeviceTelemetryRaw.cabinet_id == cabinet_id,
            DeviceTelemetryRaw.sensor_type == "hardware_status",
        ).order_by(DeviceTelemetryRaw.occurred_at_device.desc().nulls_last(),
                   DeviceTelemetryRaw.received_at_backend.desc()).limit(1))

    def _financial_guard(self, session_id):
        records = self.financial_records(session_id)
        if records:
            reject("RESET_FINANCIAL_RECORDS", "Phiên có chứng từ giao dịch. Cần đối soát hoặc bồi hoàn theo quy trình hiện có; không thể đặt lại hay xóa.", records=records)

    def request(self, session_id, admin_id, payload):
        candidate = self.db.get(ShoppingSession, session_id)
        previous = self.operation(session_id)
        if candidate is None:
            if previous and payload.confirm_session_code == previous.session_code:
                return self.response(previous)
            raise NotFoundError("Shopping session not found.")
        # Same cabinet reservation used by QR authorization. Session writers
        # share the session lock; no wallet/debt/order locks are taken here.
        lock_row(self.db, Cabinet, candidate.cabinet_id)
        session = lock_row(self.db, ShoppingSession, session_id)
        if payload.confirm_session_code != session.session_code or len(payload.reason.strip()) < 5:
            reject("RESET_CONFIRMATION_REQUIRED", "Mã phiên xác nhận không khớp hoặc thiếu lý do.")
        previous = self.operation(session_id)
        if previous:
            result = self.response(previous)
            self.db.rollback()
            return result
        self._financial_guard(session_id)
        other = self.db.scalar(select(ShoppingSession.id).where(
            ShoppingSession.cabinet_id == session.cabinet_id, ShoppingSession.id != session_id,
            ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES)).limit(1))
        if other:
            reject("RESET_SESSION_CONFLICT", "Tủ đang có phiên khác; không được xóa trạng thái của phiên đó.")
        # Persist the administrative intent even while Pi is offline/unsafe.
        # This fences checkout/unlock immediately; it does NOT authorize local
        # cleanup. Pi must observe safe physical hardware and ACK afterwards.
        waiting_error = None
        try:
            self._hardware_snapshot(session)
        except UnlockValidationError as exc:
            if exc.code != 'RESET_HARDWARE_UNSAFE':
                raise
            waiting_error = str(exc)
        operation = SessionReset(session_id=session.id, cabinet_id=session.cabinet_id,
            admin_id=admin_id, session_code=session.session_code,
            previous_status=session.status.value, reason=payload.reason.strip(), state="RESET_PENDING",
            gateway_error=waiting_error)
        self.db.add(operation)
        transition_session(session, ShoppingSessionStatus.RESET_PENDING)
        session.checkout_state = "reset_pending"
        session.checkout_version += 1
        self.db.commit()
        self.db.refresh(operation)
        logger.info('ADMIN_RESET_REQUESTED operation=%s session=%s cabinet=%s state=RESET_PENDING',
                    operation.id, operation.session_id, operation.cabinet_id)
        return self.response(operation)

    def pending(self, cabinet_id):
        commands = [self.command(row) for row in self.db.scalars(select(SessionReset).where(
            SessionReset.cabinet_id == cabinet_id, SessionReset.state == "RESET_PENDING")
            .order_by(SessionReset.created_at)).all()]
        for command in commands:
            logger.info('ADMIN_RESET_COMMAND_DELIVERED operation=%s session=%s cabinet=%s',
                        command['operation_id'], command['session_id'], cabinet_id)
        return commands

    def acknowledge(self, operation_id, cabinet_id, payload):
        operation = self.db.get(SessionReset, operation_id)
        if operation is None or operation.cabinet_id != cabinet_id or operation.session_id != payload.session_id:
            raise NotFoundError("Reset command not found for this cabinet.")
        lock_row(self.db, Cabinet, cabinet_id)
        session = lock_row(self.db, ShoppingSession, operation.session_id)
        self.db.refresh(operation)
        if operation.state == "COMPLETED":
            result = self.response(operation)
            self.db.rollback()
            logger.info('ADMIN_RESET_ACK_ACCEPTED operation=%s session=%s duplicate=true state=COMPLETED',
                        operation.id, operation.session_id)
            return result
        if session is None or session.status != ShoppingSessionStatus.RESET_PENDING:
            reject("RESET_SESSION_CONFLICT", "Trạng thái phiên không khớp yêu cầu đặt lại.")
        self._financial_guard(operation.session_id)
        if payload.outcome == "RETRYABLE_FAILURE":
            operation.gateway_error = payload.error or "Gateway reset needs retry"
        else:
            self._safe_hardware(payload.model_dump(), payload.observed_at)
            if (payload.active_session_id is not None
                    or payload.cleanup_receipt.get("operation_id") != str(operation.id)
                    or payload.cleanup_receipt.get("session_id") != str(operation.session_id)
                    or payload.cleanup_receipt.get("complete") is not True):
                reject("RESET_ACK_INVALID", "Pi chưa xác nhận dọn dữ liệu và kết thúc phiên.")
            # A newer unsafe physical observation wins over an earlier ACK.
            latest = self._newest_hardware_observation(cabinet_id)
            if latest and latest.occurred_at_device and utc(latest.occurred_at_device) > utc(payload.observed_at):
                self._safe_hardware(latest.payload_json or {}, latest.occurred_at_device)
            operation.state = "COMPLETED"
            operation.acknowledged_at = now()
            operation.gateway_error = None
            operation.gateway_receipt = payload.model_dump(mode="json")
            transition_session(session, ShoppingSessionStatus.CANCELLED)
            session.cancel_reason = f"Admin reset {operation.id}: {operation.reason}"
            session.checkout_state = "cancelled"
            session.checkout_version += 1
            cart = self.db.scalar(select(SessionCart).where(SessionCart.session_id == session.id))
            if cart:
                cart.status = "cancelled"  # Keep contents/prices for audit.
        self.db.commit()
        self.db.refresh(operation)
        logger.log(logging.INFO if operation.state == 'COMPLETED' else logging.WARNING,
                   'ADMIN_RESET_ACK_%s operation=%s session=%s state=%s error=%s',
                   'ACCEPTED' if operation.state == 'COMPLETED' else 'RETRYABLE',
                   operation.id, operation.session_id, operation.state, operation.gateway_error)
        return self.response(operation)

    def hard_delete_enabled(self):
        if not (settings.ADMIN_SESSION_HARD_DELETE_ENABLED and settings.ACADEMIC_DEMO_MODE
                and settings.RUNTIME_ENVIRONMENT == "local_academic"):
            return False
        from app.services.academic_demo_service import validate_runtime
        validate_runtime(self.db)  # Verify actual isolated database and marker.
        return True

    def hard_delete(self, session_id, admin_id, payload):
        if not self.hard_delete_enabled():
            reject("RESET_DELETE_DISABLED", "Xóa cứng chỉ được bật riêng cho môi trường thử nghiệm học thuật cô lập.")
        operation = self.operation(session_id)
        if operation is None or operation.state != "COMPLETED":
            reject("RESET_NOT_ACKNOWLEDGED", "Cần Pi xác nhận đặt lại trước khi xóa phiên thử nghiệm.")
        lock_row(self.db, Cabinet, operation.cabinet_id)
        session = lock_row(self.db, ShoppingSession, session_id)
        self.db.refresh(operation)
        if payload.confirm_session_code != operation.session_code or len(payload.reason.strip()) < 5:
            reject("RESET_CONFIRMATION_REQUIRED", "Mã phiên xác nhận không khớp.")
        self._financial_guard(session_id)
        if operation.hard_deleted_at is None and session is None:
            reject("RESET_SESSION_CONFLICT", "Phiên không còn tồn tại nhưng chưa có bằng chứng xóa thử nghiệm.")
        if operation.hard_deleted_at is None and session is not None:
            if session.status != ShoppingSessionStatus.CANCELLED:
                reject("RESET_SESSION_CONFLICT", "Chỉ xóa phiên thử nghiệm đã hủy.")
            cart = self.db.scalar(select(SessionCart).where(SessionCart.session_id == session_id))
            final = self.db.get(SessionFinalization, session_id)
            def snapshot(model):
                return jsonable_encoder({column.name: getattr(model, column.name) for column in model.__table__.columns}) if model else None
            audit = {"session": snapshot(session), "cart": snapshot(cart),
                "items": [snapshot(item) for item in cart.items] if cart else [], "finalization": snapshot(final),
                "device_event_ids": [str(v) for v in self.db.scalars(select(DeviceEvent.id).where(DeviceEvent.session_id == session_id))],
                "snapshot_ids": [str(v) for v in self.db.scalars(select(SessionCartSnapshot.id).where(SessionCartSnapshot.session_id == session_id))],
                "reason": payload.reason}
            operation.gateway_receipt = {**(operation.gateway_receipt or {}), "backend_archive": audit}
            # Retain append-only evidence; retain original identity in the reset
            # archive even where SET NULL links are needed to remove the row.
            self.db.execute(update(DeviceEvent).where(DeviceEvent.session_id == session_id).values(session_id=None))
            self.db.execute(update(SessionCartSnapshot).where(SessionCartSnapshot.session_id == session_id).values(session_id=None))
            if cart:
                self.db.execute(delete(SessionCartItem).where(SessionCartItem.cart_id == cart.id))
                self.db.execute(delete(SessionCart).where(SessionCart.id == cart.id))
            self.db.execute(delete(SessionFinalization).where(SessionFinalization.session_id == session_id))
            self.db.execute(delete(ShoppingSession).where(ShoppingSession.id == session_id))
            operation.hard_deleted_at = now()
            operation.deleted_by_admin_id = admin_id
            self.db.commit()
        return self.response(operation)

    @staticmethod
    def command(row):
        return {"operation_id": str(row.id), "session_id": str(row.session_id), "cabinet_id": str(row.cabinet_id),
                "state": row.state, "type": "CANCEL_RESET_SESSION"}

    def response(self, row):
        complete = row.state == 'COMPLETED'
        if complete:
            progress = 'Đã hủy. Pi đã xác nhận dọn phiên; tủ sẵn sàng kiểm tra cho phiên QR mới.'
        elif row.gateway_error:
            progress = 'Pi chưa xác nhận cửa đóng, khóa an toàn và dọn xong phiên. Hệ thống đang tự động thử lại.'
            if 'Different active session' in row.gateway_error:
                progress = 'Pi đang có phiên khác. Phiên này tiếp tục chờ, hệ thống tự kiểm tra lại và không xóa phiên khác.'
            elif 'Local cleanup incomplete' in row.gateway_error or 'store busy' in row.gateway_error.lower():
                progress = 'Pi chưa dọn xong dữ liệu phiên. Hệ thống đang tự động thử lại; chưa thể mở phiên mới.'
        elif (now() - utc(row.created_at)).total_seconds() >= settings.ADMIN_RESET_HARDWARE_MAX_AGE_SECONDS:
            progress = 'Chưa nhận được ACK từ Pi. Kiểm tra kết nối Pi; hệ thống vẫn tự động chờ và thử lại.'
        else:
            progress = 'Đang chờ Pi kiểm tra cửa, khóa và dọn phiên. Hệ thống tự cập nhật khi nhận ACK.'
        return {**self.command(row), "session_code": row.session_code, "reason": row.reason,
                "previous_status": row.previous_status,
                "requested_by": str(row.admin_id), "requested_at": row.created_at,
                "acknowledged_at": row.acknowledged_at, "gateway_error": row.gateway_error,
                "hard_deleted_at": row.hard_deleted_at, "hard_delete_enabled": self.hard_delete_enabled(),
                "session_status": 'cancelled' if complete else 'reset_pending',
                "automatic_retry": not complete, "progress_message": progress, "retry_after_seconds": 2}

    def describe(self, session):
        operation = self.operation(session.id)
        records = self.financial_records(session.id)
        telemetry = self.db.scalar(select(DeviceTelemetryRaw).where(
            DeviceTelemetryRaw.cabinet_id == session.cabinet_id,
            DeviceTelemetryRaw.sensor_type == "hardware_status")
            .order_by(DeviceTelemetryRaw.received_at_backend.desc()).limit(1))
        return {"id": str(session.id), "session_code": session.session_code, "user_id": str(session.user_id),
                "cabinet_id": str(session.cabinet_id), "cabinet_code": session.cabinet_code,
                "status": session.status.value, "checkout_state": session.checkout_state,
                "created_at": session.created_at, "cancel_reason": session.cancel_reason,
                "financial_records": records, "reset": self.response(operation) if operation else None,
                "hardware": {"received_at": telemetry.received_at_backend, **(telemetry.payload_json or {})} if telemetry else None,
                "hard_delete_enabled": self.hard_delete_enabled()}
