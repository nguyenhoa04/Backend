from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.order import OrderPaymentStatus, OrderStatus
from app.models.shopping_session import ShoppingSessionStatus
from app.models.wallet_transaction import (
    WalletTransaction,
    WalletTransactionStatus,
    WalletTransactionType,
)
from app.repositories.order_repository import OrderRepository
from app.repositories.payos_payment_repository import PayosPaymentRepository
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository


class PaymentService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.order_repository = OrderRepository(db)
        self.session_repository = SessionRepository(db)
        self.wallet_repository = WalletRepository(db)
        self.wallet_transaction_repository = WalletTransactionRepository(db)
        self.payos_payment_repository = PayosPaymentRepository(db)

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
                if existing_transaction.order_id != order.id or existing_transaction.transaction_type != WalletTransactionType.DEBIT:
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
        if self.payos_payment_repository.has_open_payment(order.id):
            raise ConflictError(
                "A payOS payment link is still open for this order. Cancel it before paying with the wallet."
            )

        wallet = self.wallet_repository.get_by_user_id_for_update(order.user_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        if wallet.balance < order.final_amount:
            order.payment_status = OrderPaymentStatus.FAILED
            self.order_repository.update(order)
            self.db.commit()
            raise BusinessValidationError("Insufficient wallet balance.")

        balance_before = wallet.balance
        balance_after = balance_before - order.final_amount

        transaction = WalletTransaction(
            wallet_id=wallet.id,
            order_id=order.id,
            transaction_code=f"PAY-{uuid4().hex[:12].upper()}",
            idempotency_key=idempotency_key,
            transaction_type=WalletTransactionType.DEBIT,
            status=WalletTransactionStatus.COMPLETED,
            amount=order.final_amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reference_type="order",
            reference_id=order.id,
            description=description or f"Wallet payment for order {order.order_code}",
            metadata_json={"source": "internal_wallet_payment"},
        )

        try:
            self.wallet_repository.update_balance(wallet, balance_after)
            self.wallet_transaction_repository.create(transaction)

            order.wallet_id = wallet.id
            order.payment_status = OrderPaymentStatus.PAID
            order.status = OrderStatus.COMPLETED
            self.order_repository.update(order)

            if order.shopping_session:
                order.shopping_session.status = ShoppingSessionStatus.COMPLETED
                order.shopping_session.completed_at = datetime.now(timezone.utc)
                self.session_repository.update(order.shopping_session)

            self.db.commit()
            self.db.refresh(order)
            self.db.refresh(transaction)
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
        if self.payos_payment_repository.get_fulfilled_by_order_id(order.id):
            raise BusinessValidationError("Orders paid through payOS cannot be refunded to the internal wallet.")

        wallet = self.wallet_repository.get_by_user_id_for_update(order.user_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        balance_before = wallet.balance
        balance_after = balance_before + order.final_amount

        transaction = WalletTransaction(
            wallet_id=wallet.id,
            order_id=order.id,
            transaction_code=f"REF-{uuid4().hex[:12].upper()}",
            idempotency_key=idempotency_key,
            transaction_type=WalletTransactionType.REFUND,
            status=WalletTransactionStatus.COMPLETED,
            amount=order.final_amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reference_type="order",
            reference_id=order.id,
            description=reason or f"Refund for order {order.order_code}",
            metadata_json={"source": "internal_wallet_refund"},
        )

        try:
            self.wallet_repository.update_balance(wallet, balance_after)
            self.wallet_transaction_repository.create(transaction)

            order.payment_status = OrderPaymentStatus.REFUNDED
            order.status = OrderStatus.CANCELLED
            order.refunded_amount = order.final_amount
            self.order_repository.update(order)

            self.db.commit()
            self.db.refresh(order)
            self.db.refresh(transaction)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Refund failed due to a database conflict.") from exc
        return order, transaction, wallet.balance
