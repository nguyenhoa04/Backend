from sqlalchemy import select

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError, UnlockValidationError
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.shopping_session import ShoppingSession
from app.models.user import User, UserStatus
from app.repositories.session_repository import ACTIVE_SESSION_STATUSES
from app.repositories.wallet_repository import WalletRepository
from app.services.debt_service import DebtService, whole_vnd
from app.services.terms_acceptance_service import TermsAcceptanceService
from app.services.transaction_lock import lock_row


class UnlockGuardService:
    def __init__(self, db):
        self.db = db

    def validate(self, user_id, cabinet_id, *, ignore_session_id=None, check_existing_sessions=True,
                 require_wallet=True, require_minimum=True):
        if settings.DEBT_SETTLEMENT_ENABLED:
            from app.services.terms_document_service import TermsDocumentService
            TermsDocumentService(self.db).lock_policy(shared=True)
        # All authorization paths lock user -> cabinet -> wallet -> debts. SQLite's
        # wallet repository also reserves the writer before the eligibility read.
        user = lock_row(self.db, User, user_id)
        if user is None:
            raise NotFoundError("User not found.")
        if user.status != UserStatus.ACTIVE:
            raise ConflictError("User is not allowed to access a cabinet.")
        cabinet = lock_row(self.db, Cabinet, cabinet_id)
        if cabinet is None or cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR access.")
        wallet = WalletRepository(self.db).get_by_user_id_for_update(user_id)
        minimum = settings.MIN_WALLET_BALANCE_TO_UNLOCK
        invalid_balance = False
        try:
            balance = whole_vnd(wallet.balance) if wallet is not None else None
        except BusinessValidationError:
            balance = None
            invalid_balance = True
        debts = DebtService(self.db).get_outstanding_debts(user_id, for_update=True)
        debt_total = sum(debt.remaining_amount for debt in debts)
        required_topup = None if invalid_balance else debt_total + max(0, minimum - (balance or 0))
        unpaid = self.db.scalar(select(Order).where(
            Order.user_id == user_id,
            Order.status.in_([OrderStatus.CONFIRMED, OrderStatus.COMPLETED]),
            Order.payment_status.in_([OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED,
                                      OrderPaymentStatus.PARTIALLY_PAID]),
            Order.final_amount > 0,
        ).order_by(Order.created_at).limit(1))
        from app.services.purchase_eligibility import policy_blockers
        accepted = TermsAcceptanceService(self.db).is_current_accepted(user_id)
        policy = policy_blockers(enabled=settings.DEBT_SETTLEMENT_ENABLED, unpaid=unpaid is not None,
            debt_total=debt_total, balance=balance, minimum=minimum, accepted=accepted,
            require_minimum=require_minimum)
        details = {"debt_total": debt_total, "wallet_balance": balance,
                   "minimum_balance": minimum, "required_topup": required_topup,
                   "currency": "VND", **policy}
        if unpaid is not None:
            details.update(order_id=str(unpaid.id), unpaid_order_id=str(unpaid.id))
        if invalid_balance:
            raise UnlockValidationError("WALLET_BALANCE_INVALID",
                "The VND wallet balance must be verified before a cabinet can be unlocked.", 409, **details)
        if wallet is None and require_wallet:
            raise UnlockValidationError("WALLET_NOT_FOUND",
                "An active VND wallet is required before a cabinet can be unlocked.", 404,
                **details, balance=None, required=str(minimum))
        if require_wallet and wallet is not None and (not wallet.is_active or wallet.currency != "VND"):
            raise UnlockValidationError("WALLET_UNAVAILABLE",
                "An active VND wallet is required before a cabinet can be unlocked.", 409,
                **details, balance=str(wallet.balance), required=str(minimum))
        messages = {
            "UNPAID_ORDER_EXISTS": "An earlier order still needs payment before a new shopping session can start.",
            "OUTSTANDING_DEBT": "Outstanding debt must be repaid before starting another shopping session.",
            "INSUFFICIENT_BALANCE_TO_UNLOCK": "Wallet balance is below the minimum required to start a shopping session.",
            "TERMS_REQUIRED": "Accept the current approved purchase terms before starting a shopping session.",
        }
        if policy["primary_reason"]:
            primary = policy["primary_reason"]
            if primary == "TERMS_REQUIRED":
                details["terms_version"] = TermsAcceptanceService(self.db).current_version()
            if primary == "INSUFFICIENT_BALANCE_TO_UNLOCK":
                details["shortfall_amount"] = minimum - balance
            required = unpaid.final_amount if primary == "UNPAID_ORDER_EXISTS" else debt_total if primary == "OUTSTANDING_DEBT" else minimum
            raise UnlockValidationError("TERMS_ACCEPTANCE_REQUIRED" if primary == "TERMS_REQUIRED" else primary,
                messages[primary], 409, **details, balance=str(wallet.balance) if wallet else None, required=str(required))

        if check_existing_sessions:
            user_sessions = select(ShoppingSession.id).where(
                ShoppingSession.user_id == user_id,
                ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES),
            )
            cabinet_sessions = select(ShoppingSession.id).where(
                ShoppingSession.cabinet_id == cabinet_id,
                ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES),
            )
            if ignore_session_id is not None:
                user_sessions = user_sessions.where(ShoppingSession.id != ignore_session_id)
                cabinet_sessions = cabinet_sessions.where(ShoppingSession.id != ignore_session_id)
            active_user_session = self.db.scalar(user_sessions.limit(1))
            active_cabinet_session = self.db.scalar(cabinet_sessions.limit(1))
            if active_user_session:
                raise ConflictError("User already has an active shopping session.")
            if active_cabinet_session:
                raise ConflictError("Cabinet already has an active shopping session.")
        return {**details, "terms_accepted": TermsAcceptanceService(self.db).is_current_accepted(user_id)}
