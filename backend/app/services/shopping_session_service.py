import logging
from collections.abc import Callable
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError, UnlockValidationError
from app.models.device_event import DeviceEventType
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.order import OrderPaymentStatus
from app.models.payment_attempt import PaymentAttemptStatus
from app.repositories.device_event_repository import DeviceEventRepository
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.qr_access_repository import QrAccessRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.schemas.qr_access import QrAccessTokenValidateRequest
from app.schemas.session import FinalizeCartRequest, ShoppingSessionCreate
from app.schemas.order import OrderCreateFromCartRequest, OrderItemInput
from app.services.device_event_service import DeviceEventService
from app.services.cart_inventory_service import CartInventoryService
from app.services.order_service import OrderService
from app.services.payment_service import PaymentService
from app.services.qr_access_service import QrAccessService
from app.services.session_cart_snapshot_service import SessionCartSnapshotService
from app.services.session_cart_service import SessionCartService
from app.services.live_cache_service import LiveCacheService
from app.services.state_machine import ensure_session_can_finalize
from app.services.unlock_guard_service import UnlockGuardService
from app.services.transaction_lock import lock_row
from app.models.user import User


logger = logging.getLogger(__name__)


class ShoppingSessionService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.device_event_repository = DeviceEventRepository(db)
        self.device_event_service = DeviceEventService(db)
        self.qr_access_service = QrAccessService(db)
        self.qr_access_repository = QrAccessRepository(db)
        self.session_repository = SessionRepository(db)
        self.wallet_repository = WalletRepository(db)
        self.payment_service = PaymentService(db)
        self.cart_snapshot_service = SessionCartSnapshotService(db)
        self.live_cache_service = LiveCacheService()

    def create_session_from_valid_token(self, payload: ShoppingSessionCreate) -> ShoppingSession:
        if settings.DEBT_SETTLEMENT_ENABLED:
            # Dynamic QR already locks the owner before calling the common guard.
            # Acquire policy first here too: policy -> user -> cabinet -> wallet -> debts.
            from app.services.terms_document_service import TermsDocumentService
            TermsDocumentService(self.db).lock_policy(shared=True)
        validate_payload = QrAccessTokenValidateRequest(
            token=payload.token,
            cabinet_code=payload.cabinet_code,
        )
        candidate = self.qr_access_repository.get_by_token(payload.token)
        if candidate is not None:
            lock_row(self.db, User, candidate.user_id)
            self.db.refresh(candidate)
        qr_token = self.qr_access_service.validate_qr_token(validate_payload)
        cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")

        UnlockGuardService(self.db).validate(qr_token.user_id, cabinet.id)

        session = ShoppingSession(
            session_code=f"SES-{uuid4().hex[:12].upper()}",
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

    def request_unlock_for_cabinet(self, cabinet_code: str, user_id: UUID) -> ShoppingSession:
        """
        Static QR flow: App scan QR tĩnh → gọi endpoint này để tạo session AUTHORIZED.
        Pi sẽ polling phát hiện và gửi UNLOCK qua UART.
        Không cần QR token động (qr_token_id = None).
        """
        from app.models.cabinet import CabinetStatus

        cabinet = self.cabinet_repository.get_by_code(cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR access.")

        UnlockGuardService(self.db).validate(user_id, cabinet.id)

        session = ShoppingSession(
            session_code=f"SES-{uuid4().hex[:12].upper()}",
            user_id=user_id,
            cabinet_id=cabinet.id,
            qr_token_id=None,
            status=ShoppingSessionStatus.AUTHORIZED,
        )

        try:
            self.session_repository.create(session)
            self.db.commit()
            self.db.refresh(session)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create shopping session due to a database conflict.") from exc
        return session

    def get_authorized_session_for_cabinet(self, cabinet_id: UUID) -> ShoppingSession | None:
        """Pi polling: lấy session AUTHORIZED đang chờ unlock cho cabinet này."""
        # Discover the owner first, then use the same user -> cabinet -> wallet ->
        # debt -> session lock order as QR authorization and top-up processing.
        session = self.session_repository.get_authorized_by_cabinet_id(cabinet_id)
        if session is None:
            return None
        try:
            UnlockGuardService(self.db).validate(
                session.user_id, session.cabinet_id, ignore_session_id=session.id,
            )
        except (UnlockValidationError, ConflictError, NotFoundError, BusinessValidationError):
            session.status = ShoppingSessionStatus.CANCELLED
            session.cancel_reason = "Authorization eligibility changed before unlock."
            self.db.commit()
            return None
        locked_session = self.session_repository.get_authorized_by_cabinet_id(cabinet_id, for_update=True)
        if locked_session is None or locked_session.id != session.id or locked_session.user_id != session.user_id:
            return None
        return locked_session

    def get_active_session_for_cabinet(self, cabinet_id: UUID) -> ShoppingSession | None:
        """Return the cabinet session that a restarted gateway must recover."""
        return self.session_repository.get_active_by_cabinet_id(cabinet_id)

    def open_cabinet_mock(self, *, cabinet_code: str, user_id: UUID) -> ShoppingSession:
        cabinet = self.cabinet_repository.get_by_code(cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")

        UnlockGuardService(self.db).validate(
            user_id, cabinet.id, check_existing_sessions=False,
            require_wallet=settings.DEBT_SETTLEMENT_ENABLED,
            require_minimum=settings.DEBT_SETTLEMENT_ENABLED,
        )

        # This compatibility endpoint sends no physical unlock command.
        lock_row(self.db, User, user_id)
        from app.models.cabinet import Cabinet
        lock_row(self.db, Cabinet, cabinet.id)
        if self.has_active_session_for_cabinet(cabinet.id):
            raise ConflictError("Cabinet is currently in use")
        if self.has_active_session_for_user(user_id):
            raise ConflictError("User already has an active shopping session.")

        opened_at = datetime.now(timezone.utc)
        session = ShoppingSession(
            session_code=f"SES-{uuid4().hex[:12].upper()}",
            user_id=user_id,
            cabinet_id=cabinet.id,
            status=ShoppingSessionStatus.ACTIVE,
            opened_at=opened_at,
        )

        try:
            self.session_repository.create(session)
            self.db.commit()
            self.db.refresh(session)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create shopping session due to a database conflict.") from exc

        self.live_cache_service.set_active_session(
            cabinet_code,
            session.id,
            {
                "session_id": session.id,
                "cabinet_id": cabinet_code,
                "opened_at": session.opened_at,
                "status": session.status.value,
                "user_id": session.user_id,
            },
        )
        return session

    def get_session_by_id(self, session_id: UUID) -> ShoppingSession:
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        return session

    def get_current_session_for_user(self, user_id: UUID) -> ShoppingSession | None:
        return self.session_repository.get_active_by_user_id(user_id)

    def list_sessions(self, *, offset: int = 0, limit: int = 100) -> tuple[list[ShoppingSession], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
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
    ):
        order_service = OrderService(self.db)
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
        return order_service.create_order_from_cart(order_payload, idempotency_key=idempotency_key)

    def validate_finalize_cart_request(self, session: ShoppingSession, payload: FinalizeCartRequest) -> None:
        if session.checkout_version:
            raise ConflictError("Ordered checkout requires SESSION_FINAL and its event-stream barrier.")
        from app.services.session_reset_guard import ensure_session_not_reset
        ensure_session_not_reset(self.db, session.id)
        ensure_session_can_finalize(session)
        if not payload.items:
            raise BusinessValidationError("Cart items must not be empty.")
        if not self.device_event_service.has_cart_ready_event(session.id):
            raise ConflictError("Cart is not ready for finalization yet.")
        if any(
            event.event_type == DeviceEventType.DOOR_CLOSED
            and (event.payload_json or {}).get("uncertain_events", 0) > 0
            for event in session.device_events
        ):
            raise ConflictError("Unresolved physical events block cart finalization.")

    def finalize_cart_for_session(
        self,
        session_id: UUID,
        payload: FinalizeCartRequest,
        *,
        device_cabinet_id: UUID | None = None,
        idempotency_key: str | None = None,
        on_lifecycle: Callable[[str], None] | None = None,
    ):
        session = self.get_session_by_id(session_id)
        if device_cabinet_id and session.cabinet_id != device_cabinet_id:
            raise ConflictError("Shopping session does not belong to the authenticated device cabinet.")
        self.validate_finalize_cart_request(session, payload)
        payload = CartInventoryService(self.db).normalize_finalize_request(session.cabinet_id, payload)
        self.cart_snapshot_service.create_from_finalize_cart(session_id, payload, source=payload.source or "pi")
        order = self.create_order_from_cart(session_id, payload, idempotency_key=idempotency_key)
        SessionCartService(self.db).mark_finalized(session_id)
        self.db.commit()

        if on_lifecycle:
            on_lifecycle("pending_checkout")

        return self.resume_committed_finalize(order, on_lifecycle=on_lifecycle)

    def resume_committed_finalize(self, order, *, on_lifecycle: Callable[[str], None] | None = None):
        from app.services.session_reset_guard import ensure_session_not_reset
        if order.session_id:
            ensure_session_not_reset(self.db, order.session_id, lock=False)
        # Ordered finalizations must reuse their original proof and settlement,
        # including after a restart or a formerly disabled automatic-payment gate.
        from app.models.session_finalization import SessionFinalization
        from app.schemas.session_finalization import SessionFinalRequest
        from app.services.session_finalization_service import SessionFinalizationService
        final = self.db.get(SessionFinalization, order.session_id)
        if final is not None:
            order_id, session_id = order.id, order.session_id
            if order.idempotency_key != final.final_event_id:
                raise ConflictError("Order does not belong to the immutable SESSION_FINAL.")
            SessionFinalizationService(self.db).process(session_id,
                SessionFinalRequest.model_validate(final.payload_json))
            order = self.payment_service.order_repository.get_by_id(order_id)
            session = self.get_session_by_id(session_id)
            if on_lifecycle:
                on_lifecycle(session.checkout_state or session.status.value)
            return order, session
        # Legacy cart_ready alone cannot authorize new debt. Its existing full
        # payment path keeps all of PaymentService's physical/lifecycle guards.
        # Order/inventory are already committed. Resume only the same durable
        # automatic payment, never create another order or debit after failure.
        auto_key = f"auto-pay-{order.id}"
        attempt = self.payment_service.payment_attempt_repository.get_by_idempotency_key(auto_key)
        if (settings.AUTO_PAY_ON_FINALIZE and order.payment_status != OrderPaymentStatus.PAID
                and (attempt is None or attempt.status != PaymentAttemptStatus.FAILED)):
            if on_lifecycle:
                on_lifecycle("payment_processing")
            try:
                order, _, _ = self.payment_service.complete_wallet_payment(
                    order_id=order.id,
                    description=f"Auto payment for order {order.order_code}",
                    idempotency_key=auto_key,
                )
            except (BusinessValidationError, ConflictError, NotFoundError) as exc:
                # Cart finalization is authoritative. A payment problem must not
                # make the cabinet retry finalization or duplicate the order.
                self.db.rollback()
                logger.warning("Automatic payment deferred for order %s: %s", order.id, exc)
                order = self.payment_service.order_repository.get_by_id(order.id)

        session = self.get_session_by_id(order.session_id)
        return order, session
