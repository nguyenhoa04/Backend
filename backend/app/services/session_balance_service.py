"""An authoritative, independently versioned balance projection; never mutate cart."""
import logging
from decimal import Decimal

from anyio import from_thread
from sqlalchemy import func, select

from app.core.exceptions import NotFoundError
from app.models.session_cart import SessionCart
from app.models.shopping_session import ShoppingSession
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.repositories.session_repository import ACTIVE_SESSION_STATUSES
from app.schemas.session_balance import SessionBalanceResponse

logger = logging.getLogger(__name__)


class SessionBalanceService:
    def __init__(self, db):
        self.db = db

    def get(self, session_id):
        # One SQL statement gives cart, wallet and ledger revision the same
        # database snapshot even when a top-up races a confirmed interaction.
        wallet_version = select(func.count(WalletTransaction.id)).where(
            WalletTransaction.wallet_id == Wallet.id).correlate(Wallet).scalar_subquery()
        row = self.db.execute(select(
            SessionCart.cart_version, SessionCart.source, SessionCart.subtotal,
            Wallet.balance, wallet_version,
        ).select_from(ShoppingSession)
            .outerjoin(SessionCart, SessionCart.session_id == ShoppingSession.id)
            .outerjoin(Wallet, Wallet.user_id == ShoppingSession.user_id)
            .where(ShoppingSession.id == session_id)).one_or_none()
        if row is None:
            raise NotFoundError("Shopping session not found.")
        version, source, subtotal, balance, revision = row
        # Telemetry fallback cannot create a financial warning. Commerce truth
        # comes exclusively from the persisted CONFIRMED interaction projection.
        total = subtotal if source == "pi_event" else Decimal(0)
        shortfall = max(total - (balance or Decimal(0)), Decimal(0))
        return SessionBalanceResponse(session_id=session_id, cart_version=version or 0,
            wallet_version=revision or 0, wallet_balance=balance, cart_total=total,
            shortfall_amount=shortfall, insufficient_balance=shortfall > 0)

    def publish_for_user_from_thread(self, user_id):
        from app.services.session_cart_realtime import session_cart_realtime
        try:
            sessions = list(self.db.scalars(select(ShoppingSession.id).where(
                ShoppingSession.user_id == user_id,
                ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES))))
            for session_id in sessions:
                from_thread.run(session_cart_realtime.broadcast_balance, self.get(session_id))
        except Exception:
            # Delivery failures never roll back or retry a committed top-up.
            logger.exception("SESSION_BALANCE_BROADCAST failed user=%s", user_id)
