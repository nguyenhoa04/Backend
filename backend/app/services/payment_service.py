from uuid import UUID
import logging
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import OrderPaymentStatus, OrderStatus
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.wallet_transaction import WalletTransactionType
from app.repositories.order_repository import OrderRepository
from app.repositories.payment_attempt_repository import PaymentAttemptRepository
from app.repositories.payos_payment_repository import PayosPaymentRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.services.state_machine import capture_payment, complete_session, refund_payment
from app.services.wallet_service import WalletService
from app.models.session_finalization import SessionFinalization
from app.models.debt import Debt
from app.models.device_event import DeviceEvent, DeviceEventType
from app.services.state_machine import ensure_session_can_finalize
from sqlalchemy import select

logger = logging.getLogger(__name__)


class PaymentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.order_repository = OrderRepository(db)
        self.payment_attempt_repository = PaymentAttemptRepository(db)
        self.session_repository = SessionRepository(db)
        self.wallet_repository = WalletRepository(db)
        self.wallet_transaction_repository = WalletTransactionRepository(db)
        self.wallet_service = WalletService(db)
        self.payos_payment_repository = PayosPaymentRepository(db)

    def repair_legacy_debt_for_settlement(self, order_id, *, reason, actor_id):
        """Administrative state repair only; never forgive or charge a debt."""
        from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
        from app.models.device_telemetry_raw import DeviceTelemetryRaw
        from app.models.user import User
        from app.models.cabinet import Cabinet
        from app.services.transaction_lock import lock_row
        from app.services.session_cart_service import SessionCartService
        order = self.order_repository.get_by_id_for_update(order_id)
        if order is None:
            raise NotFoundError("Order not found.")
        if (order.status not in {OrderStatus.CONFIRMED, OrderStatus.COMPLETED}
                or order.payment_status not in {OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED}
                or self.wallet_transaction_repository.get_purchase_by_order_id(order.id)):
            raise ConflictError("Only an unpaid debt without a committed purchase can be repaired.")
        session = lock_row(self.db, ShoppingSession, order.session_id) if order.session_id else None
        previous = session.status.value if session else None
        if session:
            lock_row(self.db, User, session.user_id)
            lock_row(self.db, Cabinet, session.cabinet_id)
            final = self.db.get(SessionFinalization, session.id)
            if (session.closed_at is None or session.checkout_state in {"review_required", "awaiting_events", "processing", "finalizing"}
                    or (final and final.status in {"REVIEW_REQUIRED", "AWAITING_EVENTS", "RETRYABLE_FAILURE"})):
                raise ConflictError("Physical reconciliation must be resolved before legacy debt repair.")
            latest = self.db.scalar(select(DeviceTelemetryRaw).where(
                DeviceTelemetryRaw.session_id == session.id, DeviceTelemetryRaw.sensor_type == "hardware_status",
                DeviceTelemetryRaw.received_at_backend >= session.closed_at,
            ).order_by(DeviceTelemetryRaw.received_at_backend.desc()).limit(1))
            hardware = latest.payload_json if latest else {}
            if (not hardware or hardware.get("door_state") != "closed" or hardware.get("lock_state") != "locked"
                    or hardware.get("sync_state") == "review_required"):
                raise ConflictError("Fresh closed-door and locked-cabinet telemetry is required for debt repair.")
            if self.db.scalar(select(DeviceEvent.id).where(DeviceEvent.session_id == session.id,
                    DeviceEvent.event_type == DeviceEventType.DOOR_CLOSED,
                    DeviceEvent.payload_json["uncertain_events"].as_integer() > 0).limit(1)):
                raise ConflictError("Unresolved physical events block debt repair.")
            events = list(self.db.scalars(select(DeviceEvent).where(DeviceEvent.session_id == session.id,
                DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION)))
            _, complete = SessionCartService.authoritative_interaction_version(events)
            cart = SessionCartService(self.db).get_response(session.id, authoritative_only=True)
            if not complete or (cart and {item.sku: item.quantity for item in cart.items} !=
                    {item.sku_snapshot: item.quantity for item in order.items}):
                raise ConflictError("Authoritative cart must match the existing debt order.")
            active = self.session_repository.get_active_by_user_id(session.user_id)
            cabinet_active = self.session_repository.get_active_by_cabinet_id(session.cabinet_id)
            if (active and active.id != session.id) or (cabinet_active and cabinet_active.id != session.id):
                raise ConflictError("Another session blocks legacy debt repair.")
            # Explicit audited administrative recovery, not a normal state transition.
            session.status = ShoppingSessionStatus.PENDING_CHECKOUT
            session.completed_at = None
            session.checkout_state = "pending_checkout"
            session.checkout_version += 1
            self.session_repository.update(session)
        return {"order_id": str(order.id), "payment_status": order.payment_status.value,
            "previous_session_status": previous, "session_status": session.status.value if session else None,
            "actor_id": str(actor_id), "reason": reason}

    def complete_wallet_payment(
        self,
        order_id: UUID,
        description: str | None = None,
        idempotency_key: str | None = None,
        commit: bool = True,
    ):
        # Check before the order lock: top-up repayment locks wallet -> debt ->
        # order. Debt-backed orders must never enter the full-order debit path,
        # even with the feature later disabled or the original partial key.
        self._ensure_not_debt_backed(order_id)
        order = self.order_repository.get_by_id_for_update(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        self._ensure_not_debt_backed(order_id)
        if order.payment_status == OrderPaymentStatus.PARTIALLY_PAID:
            raise ConflictError("Partially paid orders must be repaid through wallet top-ups.")

        if idempotency_key:
            existing_transaction = self.wallet_transaction_repository.get_by_idempotency_key(idempotency_key)
            if existing_transaction:
                if existing_transaction.order_id != order.id or existing_transaction.transaction_type not in {
                    WalletTransactionType.PURCHASE,
                    WalletTransactionType.DEBIT,
                }:
                    raise ConflictError("Idempotency key is already used for a different payment operation.")
                wallet = self.wallet_repository.get_by_id(existing_transaction.wallet_id)
                if not wallet:
                    raise NotFoundError("Wallet not found.")
                return order, existing_transaction, wallet.balance

        if order.payment_status == OrderPaymentStatus.PAID:
            raise ConflictError("Order has already been paid.")
        if order.payment_status == OrderPaymentStatus.REFUNDED:
            raise ConflictError("Refunded orders cannot be paid again.")
        if order.status == OrderStatus.CANCELLED:
            raise ConflictError("Cancelled orders cannot be paid.")
        if order.status not in {OrderStatus.CONFIRMED, OrderStatus.COMPLETED}:
            raise ConflictError("Only confirmed or completed unpaid orders can be paid.")

        existing_purchase = self.wallet_transaction_repository.get_purchase_by_order_id(order.id)
        if existing_purchase:
            raise ConflictError("Order has already been paid.")

        if self.payos_payment_repository.has_open_payment(order.id):
            raise ConflictError("A payOS payment link is still open for this order. Cancel it before paying with the wallet.")
        session = self._validate_payment_session(order)

        attempt = self.payment_attempt_repository.get_by_idempotency_key(idempotency_key) if idempotency_key else None
        if attempt and attempt.order_id != order.id:
            raise ConflictError("Idempotency key is already used for a different payment operation.")
        if attempt and attempt.status == PaymentAttemptStatus.FAILED:
            if attempt.failure_code == "wallet_not_found":
                raise NotFoundError(attempt.failure_message or "Wallet not found.")
            if attempt.failure_code == "payment_conflict":
                raise ConflictError(attempt.failure_message or "Payment attempt failed.")
            raise BusinessValidationError(attempt.failure_message or "Payment attempt failed.")
        wallet_for_attempt = self.wallet_repository.get_by_user_id(order.user_id)
        attempt = attempt or self.payment_attempt_repository.create(
            PaymentAttempt(
                order_id=order.id,
                user_id=order.user_id,
                wallet_id=wallet_for_attempt.id if wallet_for_attempt else None,
                idempotency_key=idempotency_key,
                amount=order.final_amount,
                currency=order.currency,
                created_at=datetime.now(timezone.utc),
            )
        )

        if not wallet_for_attempt:
            attempt.status = PaymentAttemptStatus.FAILED
            attempt.failure_code, attempt.failure_message = "wallet_not_found", "Wallet not found."
            self.payment_attempt_repository.update(attempt)
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            logger.warning("PAYMENT_FAILED order=%s code=wallet_not_found", order.id)
            raise NotFoundError("Wallet not found.")

        logger.info("PAYMENT_PROCESSING session=%s order=%s attempt=%s", order.session_id, order.id, attempt.id)

        financial_savepoint = self.db.begin_nested()
        try:
            wallet, transaction = self.wallet_service.purchase_from_wallet(
                user_id=order.user_id,
                amount=order.final_amount,
                order_id=order.id,
                session_id=order.session_id,
                description=description or f"Wallet payment for order {order.order_code}",
                idempotency_key=idempotency_key,
            )

            order.wallet_id = wallet.id
            capture_payment(order)
            self.order_repository.update(order)

            attempt.status = PaymentAttemptStatus.SUCCEEDED
            attempt.wallet_id = wallet.id
            attempt.wallet_transaction_id = transaction.id
            self.payment_attempt_repository.update(attempt)

            if order.shopping_session:
                complete_session(order.shopping_session)
                if order.shopping_session.checkout_version:
                    order.shopping_session.checkout_state = "completed"
                    order.shopping_session.checkout_version += 1
                self.session_repository.update(order.shopping_session)

            financial_savepoint.commit()
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            self.db.refresh(order)
            self.db.refresh(transaction)
            logger.info("SESSION_COMPLETED session=%s order=%s payment=paid", order.session_id, order.id)
        except (BusinessValidationError, ConflictError) as exc:
            financial_savepoint.rollback()
            attempt.status = PaymentAttemptStatus.FAILED
            attempt.failure_code = (
                "insufficient_balance"
                if str(exc) == "Insufficient wallet balance."
                else "payment_conflict" if isinstance(exc, ConflictError)
                else "payment_validation_failed"
            )
            attempt.failure_message = str(exc)
            self.payment_attempt_repository.update(attempt)
            if session and session.checkout_version:
                session.checkout_state = "payment_failed"
                session.checkout_version += 1
                self.session_repository.update(session)
            if commit:
                self.db.commit()
            else:
                self.db.flush()
            logger.warning("PAYMENT_FAILED session=%s order=%s code=%s reason=%s",
                           order.session_id, order.id, attempt.failure_code, attempt.failure_message)
            raise
        except IntegrityError as exc:
            if not commit:
                raise
            self.db.rollback()
            raise ConflictError("Payment failed due to a database conflict.") from exc
        return order, transaction, wallet.balance

    def validate_external_payment_order(self, order_id):
        """Use the current wallet branch's settlement and physical safety rules."""
        self._ensure_not_debt_backed(order_id)
        order = self.order_repository.get_by_id_for_update(order_id)
        if order is None:
            raise NotFoundError("Order not found.")
        self._ensure_not_debt_backed(order_id)
        if order.payment_status not in {OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED}:
            raise ConflictError("Only unpaid orders without debt can be paid through payOS.")
        if order.status not in {OrderStatus.CONFIRMED, OrderStatus.COMPLETED}:
            raise ConflictError("Only confirmed or completed unpaid orders can be paid.")
        if self.wallet_transaction_repository.get_purchase_by_order_id(order.id):
            raise ConflictError("Order has already been paid.")
        self._validate_payment_session(order)
        return order

    def _validate_payment_session(self, order):
        session = order.shopping_session
        if session:
            from app.services.session_cart_service import SessionCartService
            from app.services.session_reset_guard import ensure_session_not_reset
            session = ensure_session_not_reset(self.db, session.id)
            if session.status.value == "completed":
                if session.closed_at is None:
                    raise ConflictError("Legacy completed session needs verified door closure before settlement.")
            else:
                ensure_session_can_finalize(session)
            final = self.db.get(SessionFinalization, session.id)
            if (session.checkout_state in {"review_required", "awaiting_events", "processing", "finalizing"}
                    or (final and final.status in {"REVIEW_REQUIRED", "AWAITING_EVENTS"})):
                raise ConflictError("Unresolved physical events block payment.")
            if final:
                from app.services.settlement_receipt_service import SettlementReceiptService
                try:
                    SettlementReceiptService(self.db).verify_payable_order(session, final, order)
                except (BusinessValidationError, ValueError, TypeError) as exc:
                    raise ConflictError("Unresolved physical events block payment.") from exc
            if self.db.scalar(select(DeviceEvent.id).where(
                DeviceEvent.session_id == session.id,
                DeviceEvent.event_type == DeviceEventType.DOOR_CLOSED,
                DeviceEvent.payload_json["uncertain_events"].as_integer() > 0,
            ).limit(1)):
                raise ConflictError("Unresolved physical events block payment.")
            events = list(self.db.scalars(select(DeviceEvent).where(
                DeviceEvent.session_id == session.id,
                DeviceEvent.event_type == DeviceEventType.PRODUCT_INTERACTION,
            )))
            try:
                _, groups_complete = SessionCartService.authoritative_interaction_version(events)
            except BusinessValidationError as exc:
                raise ConflictError("Unresolved physical events block payment.") from exc
            if not groups_complete:
                raise ConflictError("Incomplete confirmed interaction groups block payment.")

        return session

    def _ensure_not_debt_backed(self, order_id):
        if self.db.scalar(select(Debt.id).where(Debt.order_id == order_id)):
            raise ConflictError("This order is settled through debt repayment; top up the wallet instead of paying the full order again.")

    def list_payment_attempts(self, order_id: UUID):
        order = self.order_repository.get_by_id(order_id)
        if not order:
            raise NotFoundError("Order not found.")
        return order, self.payment_attempt_repository.list_by_order_id(order_id)

    def refund_order_payment(
        self,
        order_id: UUID,
        reason: str | None = None,
        idempotency_key: str | None = None,
    ):
        order = self.order_repository.get_by_id_for_update(order_id)
        if not order:
            raise NotFoundError("Order not found.")

        if idempotency_key:
            existing_transaction = self.wallet_transaction_repository.get_by_idempotency_key(idempotency_key)
            if existing_transaction:
                if existing_transaction.order_id != order.id or existing_transaction.transaction_type != WalletTransactionType.REFUND:
                    raise ConflictError("Idempotency key is already used for a different refund operation.")
                wallet = self.wallet_repository.get_by_id(existing_transaction.wallet_id)
                if not wallet:
                    raise NotFoundError("Wallet not found.")
                return order, existing_transaction, wallet.balance

        if order.payment_status == OrderPaymentStatus.UNPAID:
            raise BusinessValidationError("Cannot refund an unpaid order.")
        if order.payment_status == OrderPaymentStatus.REFUNDED:
            raise ConflictError("Refund has already been processed for this order.")
        if order.payment_status != OrderPaymentStatus.PAID:
            raise ConflictError("Only paid orders can be refunded.")

        if self.payos_payment_repository.get_fulfilled_by_order_id(order.id):
            raise BusinessValidationError("Orders paid through payOS cannot be refunded to the internal wallet.")

        try:
            wallet, transaction = self.wallet_service.refund_to_wallet(
                user_id=order.user_id,
                amount=order.final_amount,
                order_id=order.id,
                session_id=order.session_id,
                description=reason or f"Refund for order {order.order_code}",
                idempotency_key=idempotency_key,
            )

            refund_payment(order)
            self.order_repository.update(order)

            self.db.commit()
            self.db.refresh(order)
            self.db.refresh(transaction)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Refund failed due to a database conflict.") from exc
        return order, transaction, wallet.balance
