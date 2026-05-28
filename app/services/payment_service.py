from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import OrderPaymentStatus, OrderStatus
from app.models.wallet_transaction import WalletTransactionType
from app.repositories.order_repository import OrderRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.services.state_machine import capture_payment, complete_session, mark_payment_failed, refund_payment
from app.services.wallet_service import WalletService


class PaymentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.order_repository = OrderRepository(db)
        self.session_repository = SessionRepository(db)
        self.wallet_repository = WalletRepository(db)
        self.wallet_transaction_repository = WalletTransactionRepository(db)
        self.wallet_service = WalletService(db)

    def complete_wallet_payment(
        self,
        order_id: UUID,
        description: str | None = None,
        idempotency_key: str | None = None,
    ):
        order = self.order_repository.get_by_id(order_id)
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

            if order.shopping_session:
                complete_session(order.shopping_session)
                self.session_repository.update(order.shopping_session)

            self.db.commit()
            self.db.refresh(order)
            self.db.refresh(transaction)
        except BusinessValidationError as exc:
            if str(exc) == "Insufficient wallet balance.":
                mark_payment_failed(order)
                self.order_repository.update(order)
                self.db.commit()
            raise
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Payment failed due to a database conflict.") from exc
        return order, transaction, wallet.balance

    def refund_order_payment(
        self,
        order_id: UUID,
        reason: str | None = None,
        idempotency_key: str | None = None,
    ):
        order = self.order_repository.get_by_id(order_id)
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
