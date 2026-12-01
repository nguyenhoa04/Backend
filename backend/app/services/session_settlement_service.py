"""Financial work inside the verified SESSION_FINAL transaction; never commit."""
from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.debt import Debt, DebtStatus
from app.models.order import OrderPaymentStatus, OrderStatus
from app.models.payment_attempt import PaymentAttempt, PaymentAttemptStatus
from app.models.shopping_session import ShoppingSessionStatus
from app.repositories.wallet_repository import WalletRepository
from app.services.debt_service import whole_vnd
from app.services.payment_service import PaymentService
from app.services.state_machine import complete_session, transition_order_payment
from app.services.wallet_service import WalletService


class SessionSettlementService:
    def __init__(self, db):
        self.db = db

    def settle_verified_order(self, order, session, final):
        evidence = final.payload_json or {}
        if (not settings.DEBT_SETTLEMENT_ENABLED or not settings.AUTO_PAY_ON_FINALIZE
                or final.session_id != session.id or order.session_id != session.id
                or order.user_id != session.user_id or order.idempotency_key != final.final_event_id
                or final.status != "PAYMENT_REQUIRED"
                or evidence.get("reconcile_status") != "RESOLVED"
                or evidence.get("final_status") not in {"FAST_FINAL", "RECOVERED_FINAL"}
                or not evidence.get("lock_confirmed")
                or session.status != ShoppingSessionStatus.PENDING_CHECKOUT or session.closed_at is None
                or session.checkout_state != "pending_checkout"
                or order.status != OrderStatus.CONFIRMED or order.payment_status != OrderPaymentStatus.UNPAID):
            raise ConflictError("Partial settlement requires a newly verified SESSION_FINAL order.")
        if self.db.scalar(select(Debt.id).where(Debt.order_id == order.id)):
            raise ConflictError("Order already has a debt settlement.")
        from app.repositories.payos_payment_repository import PayosPaymentRepository
        if PayosPaymentRepository(self.db).has_open_payment(order.id):
            raise ConflictError("Resolve or cancel the payOS link before wallet/debt settlement.")
        wallet = WalletRepository(self.db).get_by_user_id_for_update(order.user_id)
        if wallet is None:
            raise NotFoundError("Wallet not found.")
        WalletService._validate_wallet_for_money_movement(wallet)
        if order.currency != "VND" or wallet.currency != "VND":
            raise BusinessValidationError("Partial settlement requires a VND order and wallet.")
        total, balance = whole_vnd(order.final_amount), whole_vnd(wallet.balance)
        if total <= 0 or total > 9999999999 or balance > 9999999999:
            raise BusinessValidationError("Settlement amounts must fit the VND wallet ledger range.")
        key = f"session-payment:{session.id}"
        previous = self.db.scalar(select(PaymentAttempt).where(PaymentAttempt.idempotency_key == key))
        if previous is not None and previous.status == PaymentAttemptStatus.FAILED:
            # Preserve the definitive failed full-payment attempt. Recovery has
            # its own stable identity and must never overwrite failure history.
            key = f"session-settlement-recovery:{session.id}"
        if balance >= total:
            PaymentService(self.db).complete_wallet_payment(order.id, idempotency_key=key, commit=False)
            return "COMPLETED"

        charged = min(balance, total)
        order.wallet_id = wallet.id
        if charged:
            _, transaction = WalletService(self.db).purchase_from_wallet(
                user_id=order.user_id, amount=Decimal(charged), order_id=order.id,
                session_id=session.id, idempotency_key=key,
                description=f"Partial wallet payment for order {order.order_code}",
            )
            self.db.add(PaymentAttempt(
                order_id=order.id, user_id=order.user_id, wallet_id=wallet.id,
                wallet_transaction_id=transaction.id, idempotency_key=key,
                amount=Decimal(charged), currency="VND", status=PaymentAttemptStatus.SUCCEEDED,
            ))
            transition_order_payment(order, OrderPaymentStatus.PARTIALLY_PAID)
        remaining = total - charged
        self.db.add(Debt(user_id=order.user_id, order_id=order.id, session_id=session.id,
                         original_amount=remaining, remaining_amount=remaining, status=DebtStatus.OPEN))
        self.db.flush()
        # Checkout is settled by captured funds plus its durable debt. Financial
        # payment status remains UNPAID/PARTIALLY_PAID until actual repayment.
        complete_session(session)
        return "COMPLETED"
