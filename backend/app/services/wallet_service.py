from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.utils import generate_code, validate_pagination
from app.models.wallet import Wallet
from app.models.wallet_transaction import (
    WalletTransaction,
    WalletTransactionStatus,
    WalletTransactionType,
)
from app.repositories.user_repository import UserRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository


class WalletService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.user_repository = UserRepository(db)
        self.wallet_repository = WalletRepository(db)
        self.wallet_transaction_repository = WalletTransactionRepository(db)

    def create_wallet(self, user_id: UUID, currency: str | None = None) -> Wallet:
        user = self.user_repository.get_by_id(user_id)
        if not user:
            raise NotFoundError("User not found.")

        existing_wallet = self.wallet_repository.get_by_user_id(user_id)
        if existing_wallet:
            raise ConflictError("Wallet already exists for this user.")

        wallet = Wallet(
            user_id=user_id,
            currency=(currency or settings.DEFAULT_CURRENCY).upper(),
        )
        self.wallet_repository.create(wallet)
        self.db.commit()
        self.db.refresh(wallet)
        return wallet

    def get_wallet_by_user_id(self, user_id: UUID, *, for_update: bool = False) -> Wallet:
        user = self.user_repository.get_by_id(user_id)
        if not user:
            raise NotFoundError("User not found.")

        if for_update:
            wallet = self.wallet_repository.get_by_user_id_for_update(user_id)
        else:
            wallet = self.wallet_repository.get_by_user_id(user_id)
        if not wallet:
            raise NotFoundError("Wallet not found for this user.")
        return wallet

    def get_wallet_transactions(
        self,
        wallet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[list[WalletTransaction], int]:
        validate_pagination(offset, limit)
        wallet = self.wallet_repository.get_by_id(wallet_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        transactions = self.wallet_transaction_repository.list_by_wallet_id(
            wallet_id,
            offset=offset,
            limit=limit,
        )
        return transactions, len(transactions)

    def topup_wallet(
        self,
        user_id: UUID,
        amount: Decimal,
        description: str | None = None,
    ) -> tuple[Wallet, WalletTransaction]:
        if amount <= Decimal("0"):
            raise BusinessValidationError("Top-up amount must be greater than 0.")

        wallet = self.get_wallet_by_user_id(user_id, for_update=True)
        balance_before = wallet.balance
        balance_after = balance_before + amount

        self.wallet_repository.update_balance(wallet, balance_after)

        transaction = WalletTransaction(
            wallet_id=wallet.id,
            transaction_code=generate_code("TOPUP"),
            transaction_type=WalletTransactionType.TOPUP,
            status=WalletTransactionStatus.COMPLETED,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reference_type="wallet_topup",
            reference_id=wallet.id,
            description=description or "Mock wallet top-up",
            metadata_json={"source": "mock_topup"},
        )
        self.wallet_transaction_repository.create(transaction)
        self.db.commit()
        self.db.refresh(wallet)
        self.db.refresh(transaction)
        return wallet, transaction
