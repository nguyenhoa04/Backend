from sqlalchemy import func, select

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.models.debt import Debt
from app.models.debt_repayment import DebtRepayment
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.services.debt_service import DebtService, whole_vnd
from app.services.terms_acceptance_service import TermsAcceptanceService


class DebtQueryService:
    def __init__(self, db):
        self.db = db

    def summary(self, user_id):
        debts = DebtService(self.db).get_outstanding_debts(user_id)
        debt_total = sum(debt.remaining_amount for debt in debts)
        wallet = self.db.scalar(select(Wallet).where(Wallet.user_id == user_id))
        invalid_balance = False
        try:
            balance = whole_vnd(wallet.balance) if wallet is not None else None
        except BusinessValidationError:
            balance = None
            invalid_balance = True
        effective_balance = balance or 0
        minimum = settings.MIN_WALLET_BALANCE_TO_UNLOCK
        required_topup = debt_total + max(0, minimum - effective_balance)
        unpaid = self.db.scalar(select(Order.id).where(
            Order.user_id == user_id,
            Order.status.in_((OrderStatus.CONFIRMED, OrderStatus.COMPLETED)),
            Order.payment_status.in_((OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED, OrderPaymentStatus.PARTIALLY_PAID)),
            Order.final_amount > 0,
        ).limit(1))
        from app.services.purchase_eligibility import policy_blockers
        acceptance = TermsAcceptanceService(self.db).get_current(user_id)
        accepted = acceptance is not None
        terms_required = settings.DEBT_SETTLEMENT_ENABLED
        policy = policy_blockers(enabled=terms_required, unpaid=unpaid is not None, debt_total=debt_total,
            balance=balance, minimum=minimum, accepted=accepted)
        aliases = {"UNPAID_ORDER_EXISTS": "unpaid_order", "OUTSTANDING_DEBT": "outstanding_debt",
                   "INSUFFICIENT_BALANCE_TO_UNLOCK": "insufficient_balance", "TERMS_REQUIRED": "terms_acceptance_required"}
        reasons = [aliases[reason] for reason in policy["blockers"]]
        if wallet is None or not wallet.is_active or wallet.currency != "VND":
            reasons.insert(0, "wallet_unavailable")
        elif invalid_balance:
            reasons.insert(0, "wallet_balance_unverified")
        return {
            "outstanding_debt_total": debt_total,
            "wallet_balance": balance,
            "minimum_balance": minimum,
            "required_topup": required_topup,
            "purchase_eligible": not reasons,
            "eligibility_reasons": reasons,
            "debt_settlement_enabled": settings.DEBT_SETTLEMENT_ENABLED,
            "terms_version": acceptance.terms_version if acceptance else TermsAcceptanceService(self.db).current_version(),
            **policy,
            "terms_acceptance_required": terms_required,
            "terms_accepted": accepted,
        }

    def list_debts(self, user_id, *, offset=0, limit=20):
        self._validate_page(offset, limit)
        statement = select(Debt).where(Debt.user_id == user_id).order_by(Debt.created_at.desc(), Debt.id)
        items = list(self.db.scalars(statement.offset(offset).limit(limit)))
        total = self.db.scalar(select(func.count(Debt.id)).where(Debt.user_id == user_id)) or 0
        return items, total

    def get_debt(self, user_id, debt_id):
        debt = self.db.scalar(select(Debt).where(Debt.id == debt_id, Debt.user_id == user_id))
        if debt is None:
            raise NotFoundError("Debt not found.")
        return debt

    def list_repayments(self, user_id, *, offset=0, limit=20, debt_id=None):
        if limit is None:
            if offset < 0:
                raise BusinessValidationError("Offset must be nonnegative.")
        else:
            self._validate_page(offset, limit)
        statement = select(DebtRepayment, WalletTransaction.reference_id).join(
            Debt, Debt.id == DebtRepayment.debt_id).join(
            WalletTransaction, WalletTransaction.id == DebtRepayment.wallet_transaction_id
        ).where(Debt.user_id == user_id)
        if debt_id is not None:
            statement = statement.where(Debt.id == debt_id)
        statement = statement.order_by(DebtRepayment.repaid_at, DebtRepayment.id)
        if limit is not None:
            statement = statement.offset(offset).limit(limit)
        rows = self.db.execute(statement).all()
        total_statement = select(func.count(DebtRepayment.id)).join(
            Debt, Debt.id == DebtRepayment.debt_id).where(Debt.user_id == user_id)
        if debt_id is not None:
            total_statement = total_statement.where(Debt.id == debt_id)
        total = self.db.scalar(total_statement) or 0
        return [(allocation, topup_id) for allocation, topup_id in rows], total

    def debt_response(self, user_id, debt):
        repayments, _ = self.list_repayments(user_id, debt_id=debt.id, limit=None)
        return {
            "id": debt.id, "user_id": debt.user_id, "order_id": debt.order_id,
            "session_id": debt.session_id, "original_amount": debt.original_amount,
            "remaining_amount": debt.remaining_amount, "currency": debt.currency,
            "status": debt.status.value, "due_at": debt.due_at,
            "write_off_at": debt.write_off_at, "written_off_at": debt.written_off_at,
            "created_at": debt.created_at, "updated_at": debt.updated_at,
            "repayments": [self.repayment_response(row, topup) for row, topup in repayments],
        }

    @staticmethod
    def repayment_response(allocation, topup_id):
        return {
            "id": allocation.id, "debt_id": allocation.debt_id,
            "wallet_transaction_id": allocation.wallet_transaction_id,
            "topup_id": topup_id, "amount": allocation.amount,
            "repaid_at": allocation.repaid_at,
        }

    @staticmethod
    def _validate_page(offset, limit):
        if offset < 0 or not 1 <= limit <= 100:
            raise BusinessValidationError("Offset must be nonnegative and limit must be between 1 and 100.")
