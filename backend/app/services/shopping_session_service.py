from decimal import Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.utils import generate_code, utcnow, validate_pagination
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.qr_access_repository import QrAccessRepository
from app.repositories.locking import lock_and_refresh
from app.repositories.order_repository import OrderRepository
from app.repositories.session_repository import ACTIVE_SESSION_STATUSES, SessionRepository
from app.schemas.order import OrderCreateFromCartRequest, OrderItemInput
from app.schemas.qr_access import QrAccessTokenValidateRequest
from app.schemas.session import FinalizeCartRequest, ShoppingSessionCreate
from app.services.device_event_service import DeviceEventService
from app.services.order_service import OrderService
from app.services.qr_access_service import QrAccessService


class ShoppingSessionService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.qr_access_repository = QrAccessRepository(db)
        self.session_repository = SessionRepository(db)
        self.order_repository = OrderRepository(db)
        self.device_event_service = DeviceEventService(db)
        self.order_service = OrderService(db)
        self.qr_access_service = QrAccessService(db)

    def create_session_from_valid_token(self, payload: ShoppingSessionCreate) -> ShoppingSession:
        existing_qr_token = self.qr_access_repository.get_by_token(payload.token)
        if existing_qr_token and existing_qr_token.cabinet and existing_qr_token.cabinet.cabinet_code == payload.cabinet_code:
            existing_session = self.session_repository.get_by_qr_token_id(existing_qr_token.id)
            if existing_session:
                return existing_session

        validate_payload = QrAccessTokenValidateRequest(
            token=payload.token,
            cabinet_code=payload.cabinet_code,
        )
        qr_token = self.qr_access_service.validate_qr_token(validate_payload)
        cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")

        if self.has_active_session_for_user(qr_token.user_id):
            raise ConflictError("User already has an active shopping session.")
        if self.has_active_session_for_cabinet(cabinet.id):
            raise ConflictError("Cabinet already has an active shopping session.")

        session = ShoppingSession(
            session_code=generate_code("SES"),
            user_id=qr_token.user_id,
            cabinet_id=cabinet.id,
            qr_token_id=qr_token.id,
            status=ShoppingSessionStatus.AUTHORIZED,
        )

        try:
            self.session_repository.create(session)
            self.qr_access_service.mark_token_used(qr_token)
            self.db.commit()
            self.db.refresh(session)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create shopping session due to a database conflict.") from exc
        return session

    def get_session_by_id(self, session_id: UUID) -> ShoppingSession:
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        return session

    def list_sessions(self, *, offset: int = 0, limit: int = 100) -> tuple[list[ShoppingSession], int]:
        validate_pagination(offset, limit)
        sessions = self.session_repository.list_all(offset=offset, limit=limit)
        return sessions, len(sessions)

    def has_active_session_for_user(self, user_id: UUID) -> bool:
        return self.session_repository.get_active_by_user_id(user_id) is not None

    def has_active_session_for_cabinet(self, cabinet_id: UUID) -> bool:
        return self.session_repository.get_active_by_cabinet_id(cabinet_id) is not None

    def create_order_from_cart(
        self,
        session_id: UUID,
        payload: FinalizeCartRequest,
        *,
        idempotency_key: str | None = None,
    ) -> Order:
        order_payload = OrderCreateFromCartRequest(
            session_id=session_id,
            items=[
                OrderItemInput(
                    product_id=item.product_id,
                    sku_snapshot=item.sku,
                    product_name_snapshot=item.name,
                    unit_price=item.unit_price,
                    quantity=item.quantity,
                )
                for item in payload.items
            ],
            discount_amount=Decimal("0.00"),
            note=payload.note,
        )
        return self.order_service.create_order_from_cart(order_payload, idempotency_key=idempotency_key)

    def validate_finalize_cart_request(self, session: ShoppingSession, payload: FinalizeCartRequest) -> None:
        if session.status != ShoppingSessionStatus.PENDING_CHECKOUT:
            raise ConflictError("Shopping session is not ready for cart finalization.")
        if not payload.items:
            raise BusinessValidationError("Cart items must not be empty.")
        if not self.device_event_service.has_cart_ready_event(session.id):
            raise ConflictError("Cart is not ready for finalization yet.")

    def finalize_cart_for_session(
        self,
        session_id: UUID,
        payload: FinalizeCartRequest,
        *,
        device_cabinet_id: UUID | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Order, ShoppingSession]:
        session = self.get_session_by_id(session_id)
        if device_cabinet_id and session.cabinet_id != device_cabinet_id:
            raise ConflictError("Shopping session does not belong to the authenticated device cabinet.")
        self.validate_finalize_cart_request(session, payload)
        order = self.create_order_from_cart(session_id, payload, idempotency_key=idempotency_key)
        session = self.get_session_by_id(session_id)
        return order, session

    def cancel_session(
        self,
        session_id: UUID,
        reason: str,
        *,
        device_cabinet_id: UUID | None = None,
    ) -> ShoppingSession:
        """Close a session that will not be paid: empty cart, or orphaned by a gateway restart.

        Any unpaid order attached to the session is cancelled too, so it can no longer be paid.
        Cancelling an already-cancelled session returns it unchanged, so device retries are safe.
        """
        session = self.get_session_by_id(session_id)
        if device_cabinet_id and session.cabinet_id != device_cabinet_id:
            raise ConflictError("Shopping session does not belong to the authenticated device cabinet.")
        # Re-read under row locks so a concurrent finalize-cart or payment cannot interleave with
        # the checks below (PaymentService locks the order row the same way). No-op on SQLite.
        lock_and_refresh(self.db, session)
        if session.status == ShoppingSessionStatus.CANCELLED:
            return session
        if session.status not in ACTIVE_SESSION_STATUSES:
            raise ConflictError(f"Only active sessions can be cancelled; this session is {session.status.value}.")

        order = self.order_repository.get_by_session_id(session.id)
        if order:
            lock_and_refresh(self.db, order)
        if order and order.payment_status == OrderPaymentStatus.PAID:
            raise ConflictError("The session's order is already paid; refund it instead of cancelling.")

        try:
            if order:
                order.status = OrderStatus.CANCELLED
                self.order_repository.update(order)
            session.status = ShoppingSessionStatus.CANCELLED
            session.cancel_reason = reason
            if session.closed_at is None:
                session.closed_at = utcnow()
            self.session_repository.update(session)
            self.db.commit()
            self.db.refresh(session)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to cancel shopping session due to a database conflict.") from exc
        return session
