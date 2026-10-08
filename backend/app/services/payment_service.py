from uuid import UUID
import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import OrderPaymentStatus, OrderStatus
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.wallet_transaction import WalletTransactionType
from app.repositories.order_repository import OrderRepository
from app.repositories.payment_attempt_repository import PaymentAttemptRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.services.state_machine import capture_payment, complete_session, refund_payment
from app.services.wallet_service import WalletService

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

    def complete_wallet_payment(
        self,
        order_id: UUID,
        description: str | None = None,
        idempotency_key: str | None = None,
        commit: bool = True,
    ):
        order = self.order_repository.get_by_id_for_update(order_id)
        if not order:
            raise NotFoundError("Order not found.")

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

        existing_purchase = self.wallet_transaction_repository.get_purchase_by_order_id(order.id)
        if existing_purchase:
            raise ConflictError("Order has already been paid.")

        attempt = self.payment_attempt_repository.get_by_idempotency_key(idempotency_key) if idempotency_key else None
        if attempt and attempt.order_id != order.id:
            raise ConflictError("Idempotency key is already used for a different payment operation.")
        if attempt and attempt.status == PaymentAttemptStatus.FAILED:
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
                self.session_repository.update(order.shopping_session)

            if commit:
                self.db.commit()
            else:
                self.db.flush()
            self.db.refresh(order)
            self.db.refresh(transaction)
            logger.info("SESSION_COMPLETED session=%s order=%s payment=paid", order.session_id, order.id)
        except BusinessValidationError as exc:
            attempt.status = PaymentAttemptStatus.FAILED
            attempt.failure_code = (
                "insufficient_balance"
                if str(exc) == "Insufficient wallet balance."
                else "payment_validation_failed"
            )
            attempt.failure_message = str(exc)
            self.payment_attempt_repository.update(attempt)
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
