"""Allocate incoming wallet funds; the caller owns the transaction/commit."""
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.session_finalization import SessionFinalization
from app.models.shopping_session import ShoppingSession
from app.models.shopping_session import ShoppingSessionStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import (
    WalletTransaction, WalletTransactionDirection, WalletTransactionStatus, WalletTransactionType,
)
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.services.transaction_lock import lock_row
from app.services.state_machine import capture_payment, complete_session, transition_order_payment


def whole_vnd(value: Decimal) -> int:
    if (not isinstance(value, Decimal) or not value.is_finite()
            or value != value.to_integral_value() or not 0 <= value < 2**63):
        raise BusinessValidationError("VND amounts must be nonnegative, exact whole numbers within range.")
    return int(value)


class DebtService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_outstanding_debts(self, user_id: UUID, *, for_update: bool = False) -> list[Debt]:
        statement = select(Debt).where(
            Debt.user_id == user_id,
            Debt.remaining_amount > 0,
            Debt.status.in_((DebtStatus.OPEN, DebtStatus.PARTIALLY_PAID, DebtStatus.WRITTEN_OFF)),
        ).order_by(Debt.created_at, Debt.id).execution_options(populate_existing=True)
        if for_update:
            statement = statement.with_for_update()
        return list(self.db.scalars(statement))

    def repay_from_topup(self, wallet: Wallet, topup: WalletTransaction) -> int:
        # Serialize all allocations through the same wallet lock as top-ups.
        wallet = lock_row(self.db, Wallet, wallet.id)
        if (wallet is None or topup.wallet_id != wallet.id or topup.user_id != wallet.user_id
                or topup.transaction_type != WalletTransactionType.TOPUP
                or topup.direction != WalletTransactionDirection.CREDIT
                or topup.status != WalletTransactionStatus.COMPLETED
                or not topup.idempotency_key
                or not ((topup.metadata_json or {}).get("debt_repayment_enabled")
                        or (topup.metadata_json or {}).get("debt_settlement_enabled"))):
            raise ConflictError("Repayment requires an eligible, traceable wallet top-up.")
        key = f"debt-repayment:{topup.id}"
        existing = WalletTransactionRepository(self.db).get_by_idempotency_key(key)
        if existing:
            if (existing.wallet_id != wallet.id or existing.reference_id != topup.id
                    or existing.transaction_type != WalletTransactionType.DEBT_REPAYMENT):
                raise ConflictError("Repayment idempotency key belongs to a different operation.")
            return whole_vnd(existing.amount)

        expected = (topup.metadata_json or {}).get("debt_allocations")
        if not isinstance(expected, list):
            raise ConflictError("Top-up is missing its original debt allocation plan.")
        # An empty original plan is a durable no-repayment decision. A repeated
        # call must never collect debts created after that top-up committed.
        if not expected:
            return 0
        plan = self._plan(wallet, topup.amount)
        if self._allocation_metadata(plan) != expected:
            raise ConflictError("Top-up debt allocation plan no longer matches outstanding debt.")
        total = sum(amount for _, amount in plan)

        from app.services.wallet_service import WalletService
        movement = WalletService(self.db).debit_wallet(
            wallet=wallet, amount=Decimal(total),
            transaction_type=WalletTransactionType.DEBT_REPAYMENT,
            transaction_code_prefix="DEBT", idempotency_key=key,
            reference_type="wallet_topup", reference_id=topup.id,
            description="Automatic debt repayment from wallet top-up",
            metadata_json={"topup_id": str(topup.id), "allocations": expected},
        )
        for debt, amount in plan:
            self.db.add(DebtRepayment(
                debt_id=debt.id, wallet_transaction_id=movement.id, amount=amount,
                idempotency_key=f"debt-allocation:{topup.id}:{debt.id}",
            ))
            debt.remaining_amount -= amount
            debt.status = DebtStatus.PAID if debt.remaining_amount == 0 else DebtStatus.PARTIALLY_PAID
            # Preserve due/write-off dates, including the actual write-off audit.
        self.db.flush()
        for debt, _ in plan:
            self._update_order_payment(debt)
        self.db.flush()
        return total

    def plan_for_topup(self, wallet: Wallet, amount: Decimal) -> list[dict]:
        """Freeze the plan into the new TOPUP entry while holding its wallet lock."""
        return self._allocation_metadata(self._plan(wallet, amount))

    @staticmethod
    def _allocation_metadata(plan: list[tuple[Debt, int]]) -> list[dict]:
        return [{"debt_id": str(debt.id), "amount": amount} for debt, amount in plan]

    def _plan(self, wallet: Wallet, amount: Decimal) -> list[tuple[Debt, int]]:
        debts = self.get_outstanding_debts(wallet.user_id, for_update=True)
        if not debts:
            return []
        if wallet.currency != "VND":
            raise BusinessValidationError("VND debts cannot be repaid from a different wallet currency.")
        available = whole_vnd(amount)
        plan: list[tuple[Debt, int]] = []
        for debt in debts:
            if available == 0:
                break
            self._validate_debt(debt, wallet)
            amount = min(available, debt.remaining_amount)
            plan.append((debt, amount))
            available -= amount
        return plan

    def _validate_debt(self, debt: Debt, wallet: Wallet) -> None:
        order = self.db.scalar(select(Order).where(Order.id == debt.order_id).execution_options(populate_existing=True))
        if order is not None and order.user_id == wallet.user_id:
            order = lock_row(self.db, Order, order.id)
        if (order is None or debt.currency != "VND" or order.currency != "VND"
                or order.user_id != wallet.user_id or order.session_id != debt.session_id
                or (order.wallet_id is not None and order.wallet_id != wallet.id)
                or order.status not in {OrderStatus.CONFIRMED, OrderStatus.COMPLETED}
                or order.payment_status not in {OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED, OrderPaymentStatus.PARTIALLY_PAID}):
            raise ConflictError("Debt ownership, currency or order state is inconsistent.")
        captured = self._captured_amount(debt, wallet)
        if captured != whole_vnd(order.final_amount) - debt.remaining_amount:
            raise ConflictError("Debt allocations do not reconcile with the order's captured amount.")
        if debt.session_id:
            session = self.db.scalar(select(ShoppingSession).where(
                ShoppingSession.id == debt.session_id).execution_options(populate_existing=True))
            final = self.db.scalar(select(SessionFinalization).where(
                SessionFinalization.session_id == debt.session_id).execution_options(populate_existing=True))
            if (session is None or session.user_id != wallet.user_id or session.closed_at is None
                    or session.checkout_state in {"review_required", "awaiting_events", "processing", "finalizing"}
                    or (final and final.status in {"REVIEW_REQUIRED", "AWAITING_EVENTS", "RETRYABLE_FAILURE"})):
                raise ConflictError("Physical reconciliation must be resolved before debt repayment.")

    def _captured_amount(self, debt: Debt, wallet: Wallet) -> int:
        purchase = WalletTransactionRepository(self.db).get_purchase_by_order_id(debt.order_id)
        initial = 0
        if purchase:
            if (purchase.wallet_id != wallet.id or purchase.user_id != wallet.user_id
                    or purchase.status != WalletTransactionStatus.COMPLETED
                    or purchase.direction != WalletTransactionDirection.DEBIT):
                raise ConflictError("Initial order capture is inconsistent with the debt.")
            initial = whole_vnd(purchase.amount)
        order = self.db.get(Order, debt.order_id)
        if initial + debt.original_amount != whole_vnd(order.final_amount):
            raise ConflictError("Original debt and initial capture do not reconcile with the order.")
        allocations = list(self.db.scalars(select(DebtRepayment).where(DebtRepayment.debt_id == debt.id)))
        for allocation in allocations:
            movement = self.db.get(WalletTransaction, allocation.wallet_transaction_id)
            if (movement is None or movement.wallet_id != wallet.id or movement.user_id != wallet.user_id
                    or movement.status != WalletTransactionStatus.COMPLETED
                    or movement.direction != WalletTransactionDirection.DEBIT
                    or movement.transaction_type != WalletTransactionType.DEBT_REPAYMENT):
                raise ConflictError("Debt allocation references an invalid repayment ledger movement.")
            allocated = self.db.scalar(select(func.sum(DebtRepayment.amount)).where(
                DebtRepayment.wallet_transaction_id == movement.id)) or 0
            if allocated != whole_vnd(movement.amount):
                raise ConflictError("Repayment ledger movement does not reconcile with its allocations.")
        return initial + sum(allocation.amount for allocation in allocations)

    def _update_order_payment(self, debt: Debt) -> None:
        order = self.db.get(Order, debt.order_id)  # Already locked under wallet -> debt -> order.
        wallet = self.db.get(Wallet, order.wallet_id) if order.wallet_id else self.db.scalar(
            select(Wallet).where(Wallet.user_id == debt.user_id))
        captured = self._captured_amount(debt, wallet)
        total = whole_vnd(order.final_amount)
        if captured != total - debt.remaining_amount:
            raise ConflictError("Repayment does not reconcile with the remaining debt.")
        if debt.remaining_amount == 0:
            capture_payment(order)
        elif captured:
            transition_order_payment(order, OrderPaymentStatus.PARTIALLY_PAID)
        if debt.session_id:
            session = lock_row(self.db, ShoppingSession, debt.session_id)
            if debt.remaining_amount == 0 and session.status == ShoppingSessionStatus.PENDING_CHECKOUT:
                complete_session(session)
                if session.checkout_version:
                    session.checkout_state = "completed"
            # Every repayment changes the current receipt, including partial
            # repayments after the physical checkout has already completed.
            if session.checkout_version:
                session.checkout_version += 1
