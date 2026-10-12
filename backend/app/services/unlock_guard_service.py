from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, UnlockValidationError
from app.models.cabinet import Cabinet, CabinetStatus
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.user import User, UserStatus
from app.repositories.session_repository import SessionRepository
from app.repositories.wallet_repository import WalletRepository
from app.services.transaction_lock import lock_row


class UnlockGuardService:
    def __init__(self, db):
        self.db = db

    def validate(self, user_id, cabinet_id):
        # The user lock serializes static/dynamic/mock authorization even across
        # different cabinets. Wallet movements use the wallet row lock below.
        user = lock_row(self.db, User, user_id)
        if user is None:
            raise NotFoundError("User not found.")
        if user.status != UserStatus.ACTIVE:
            raise ConflictError("User is not allowed to access a cabinet.")
        cabinet = lock_row(self.db, Cabinet, cabinet_id)
        if cabinet is None or cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR access.")
        wallet = WalletRepository(self.db).get_by_user_id_for_update(user_id)
        required = Decimal(settings.MIN_WALLET_BALANCE_TO_UNLOCK)
        if wallet is None:
            raise UnlockValidationError("WALLET_NOT_FOUND",
                "Bạn chưa có ví. Vui lòng tạo ví và nạp tiền trước khi mở tủ.", 404,
                balance=None, required=str(required), currency="VND")
        if not wallet.is_active or wallet.currency != "VND":
            raise ConflictError("An active VND wallet is required to unlock.")
        unpaid = self.db.scalar(select(Order).where(
            Order.user_id == user_id,
            Order.status.in_([OrderStatus.CONFIRMED, OrderStatus.COMPLETED]),
            Order.payment_status.in_([OrderPaymentStatus.UNPAID, OrderPaymentStatus.FAILED]),
            Order.final_amount > 0,
        ).order_by(Order.created_at).limit(1))
        if unpaid:
            raise UnlockValidationError("UNPAID_ORDER_EXISTS",
                "Bạn còn đơn hàng chưa thanh toán. Vui lòng nạp tiền và thanh toán đơn hàng trước khi mở tủ.",
                409, balance=str(wallet.balance), required=str(unpaid.final_amount),
                order_id=str(unpaid.id), currency="VND")
        if wallet.balance < required:
            raise UnlockValidationError("INSUFFICIENT_BALANCE_TO_UNLOCK",
                "Số dư ví không đủ để mở tủ. Vui lòng nạp tiền vào ví rồi thử lại.", 409,
                balance=str(wallet.balance), required=str(required),
                shortfall_amount=str(required - wallet.balance), currency="VND")
        sessions = SessionRepository(self.db)
        if sessions.get_active_by_user_id(user_id):
            raise ConflictError("User already has an active shopping session.")
        if sessions.get_active_by_cabinet_id(cabinet_id):
            raise ConflictError("Cabinet already has an active shopping session.")
