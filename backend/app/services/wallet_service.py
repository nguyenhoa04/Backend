from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.config import settings
from app.models.wallet import Wallet
from app.models.wallet_transaction import (
    WalletTransaction,
    WalletTransactionDirection,
    WalletTransactionStatus,
    WalletTransactionType,
)
from app.repositories.user_repository import UserRepository
from app.repositories.wallet_repository import WalletRepository
from app.repositories.wallet_transaction_repository import WalletTransactionRepository
from app.schemas.wallet import WalletReconciliationMismatch, WalletReconciliationResult
from app.services.transaction_lock import lock_row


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

    def get_wallet_by_user_id(self, user_id: UUID) -> Wallet:
        user = self.user_repository.get_by_id(user_id)
        if not user:
            raise NotFoundError("User not found.")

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
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")

        wallet = self.wallet_repository.get_by_id(wallet_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        transactions = self.wallet_transaction_repository.list_by_wallet_id(
            wallet_id,
            offset=offset,
            limit=limit,
        )
        return transactions, len(transactions)

    def reconcile_wallet(self, wallet_id: UUID) -> WalletReconciliationResult:
        wallet = self.wallet_repository.get_by_id(wallet_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")
        mismatch = self._reconcile_wallet(wallet)
        mismatches = [mismatch] if mismatch else []
        return WalletReconciliationResult(
            checked_wallets=1,
            mismatch_count=len(mismatches),
            mismatches=mismatches,
        )

    def reconcile_all_wallets(self) -> WalletReconciliationResult:
        wallets = self.wallet_repository.list_all()
        mismatches = [
            mismatch
            for wallet in wallets
            if (mismatch := self._reconcile_wallet(wallet)) is not None
        ]
        return WalletReconciliationResult(
            checked_wallets=len(wallets),
            mismatch_count=len(mismatches),
            mismatches=mismatches,
        )

    def topup_wallet(
        self,
        user_id: UUID,
        amount: Decimal,
        description: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Wallet, WalletTransaction]:
        wallet = self.wallet_repository.get_by_user_id_for_update(user_id)
        if not wallet:
            raise NotFoundError("Wallet not found for this user.")

        existing_transaction = self._get_idempotent_transaction(
            idempotency_key,
            expected_type=WalletTransactionType.TOPUP,
            wallet_id=wallet.id,
        )
        if existing_transaction:
            return wallet, existing_transaction

        transaction = self.credit_wallet(
            wallet=wallet,
            amount=amount,
            transaction_type=WalletTransactionType.TOPUP,
            transaction_code_prefix="TOPUP",
            idempotency_key=idempotency_key,
            reference_type="wallet_topup",
            reference_id=wallet.id,
            description=description or "Mock wallet top-up",
            metadata_json={"source": "mock_topup"},
        )
        self.db.commit()
        self.db.refresh(wallet)
        self.db.refresh(transaction)
        from app.services.session_balance_service import SessionBalanceService
        SessionBalanceService(self.db).publish_for_user_from_thread(user_id)
        return wallet, transaction

    def _reconcile_wallet(self, wallet: Wallet) -> WalletReconciliationMismatch | None:
        latest_transaction = self.wallet_transaction_repository.get_latest_by_wallet_id(wallet.id)
        ledger_balance_after = (
            latest_transaction.balance_after
            if latest_transaction is not None
            else Decimal("0.00")
        )
        difference = wallet.balance - ledger_balance_after
        if difference == Decimal("0.00"):
            return None
        return WalletReconciliationMismatch(
            wallet_id=wallet.id,
            user_id=wallet.user_id,
            wallet_balance=wallet.balance,
            ledger_balance_after=ledger_balance_after,
            difference=difference,
            latest_transaction_id=latest_transaction.id if latest_transaction else None,
        )

    def purchase_from_wallet(
        self,
        *,
        user_id: UUID,
        amount: Decimal,
        order_id: UUID,
        session_id: UUID | None = None,
        description: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Wallet, WalletTransaction]:
        wallet = self.wallet_repository.get_by_user_id_for_update(user_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        existing_transaction = self._get_idempotent_transaction(
            idempotency_key,
            expected_type=WalletTransactionType.PURCHASE,
            wallet_id=wallet.id,
            order_id=order_id,
            legacy_expected_types={WalletTransactionType.DEBIT},
        )
        if existing_transaction:
            return wallet, existing_transaction

        transaction = self.debit_wallet(
            wallet=wallet,
            amount=amount,
            transaction_type=WalletTransactionType.PURCHASE,
            transaction_code_prefix="PAY",
            order_id=order_id,
            session_id=session_id,
            idempotency_key=idempotency_key,
            reference_type="order",
            reference_id=order_id,
            description=description,
            metadata_json={"source": "internal_wallet_payment"},
        )
        return wallet, transaction

    def refund_to_wallet(
        self,
        *,
        user_id: UUID,
        amount: Decimal,
        order_id: UUID,
        session_id: UUID | None = None,
        description: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Wallet, WalletTransaction]:
        wallet = self.wallet_repository.get_by_user_id_for_update(user_id)
        if not wallet:
            raise NotFoundError("Wallet not found.")

        existing_transaction = self._get_idempotent_transaction(
            idempotency_key,
            expected_type=WalletTransactionType.REFUND,
            wallet_id=wallet.id,
            order_id=order_id,
        )
        if existing_transaction:
            return wallet, existing_transaction

        transaction = self.credit_wallet(
            wallet=wallet,
            amount=amount,
            transaction_type=WalletTransactionType.REFUND,
            transaction_code_prefix="REF",
            order_id=order_id,
            session_id=session_id,
            idempotency_key=idempotency_key,
            reference_type="order",
            reference_id=order_id,
            description=description,
            metadata_json={"source": "internal_wallet_refund"},
        )
        return wallet, transaction

    def credit_wallet(
        self,
        *,
        wallet: Wallet,
        amount: Decimal,
        transaction_type: WalletTransactionType,
        transaction_code_prefix: str,
        order_id: UUID | None = None,
        session_id: UUID | None = None,
        idempotency_key: str | None = None,
        reference_type: str | None = None,
        reference_id: UUID | None = None,
        description: str | None = None,
        metadata_json: dict | None = None,
    ) -> WalletTransaction:
        return self._create_ledger_entry(
            wallet=wallet,
            direction=WalletTransactionDirection.CREDIT,
            amount=amount,
            transaction_type=transaction_type,
            transaction_code_prefix=transaction_code_prefix,
            order_id=order_id,
            session_id=session_id,
            idempotency_key=idempotency_key,
            reference_type=reference_type,
            reference_id=reference_id,
            description=description,
            metadata_json=metadata_json,
        )

    def debit_wallet(
        self,
        *,
        wallet: Wallet,
        amount: Decimal,
        transaction_type: WalletTransactionType,
        transaction_code_prefix: str,
        order_id: UUID | None = None,
        session_id: UUID | None = None,
        idempotency_key: str | None = None,
        reference_type: str | None = None,
        reference_id: UUID | None = None,
        description: str | None = None,
        metadata_json: dict | None = None,
    ) -> WalletTransaction:
        return self._create_ledger_entry(
            wallet=wallet,
            direction=WalletTransactionDirection.DEBIT,
            amount=amount,
            transaction_type=transaction_type,
            transaction_code_prefix=transaction_code_prefix,
            order_id=order_id,
            session_id=session_id,
            idempotency_key=idempotency_key,
            reference_type=reference_type,
            reference_id=reference_id,
            description=description,
            metadata_json=metadata_json,
        )

    def _create_ledger_entry(
        self,
        *,
        wallet: Wallet,
        direction: WalletTransactionDirection,
        amount: Decimal,
        transaction_type: WalletTransactionType,
        transaction_code_prefix: str,
        order_id: UUID | None,
        session_id: UUID | None,
        idempotency_key: str | None,
        reference_type: str | None,
        reference_id: UUID | None,
        description: str | None,
        metadata_json: dict | None,
    ) -> WalletTransaction:
        wallet = lock_row(self.db, Wallet, wallet.id)
        if wallet is None:
            raise NotFoundError("Wallet not found.")
        self._validate_wallet_for_money_movement(wallet)
        self._validate_amount(amount)
        if wallet.currency == "VND" and amount != amount.to_integral_value():
            raise BusinessValidationError("VND amounts must be whole numbers.")

        balance_before = wallet.balance
        if direction == WalletTransactionDirection.DEBIT:
            if balance_before < amount:
                raise BusinessValidationError("Insufficient wallet balance.")
            balance_after = balance_before - amount
        else:
            balance_after = balance_before + amount

        now = datetime.now(timezone.utc)
        self.wallet_repository.update_balance(wallet, balance_after)
        transaction = WalletTransaction(
            wallet_id=wallet.id,
            user_id=wallet.user_id,
            order_id=order_id,
            session_id=session_id,
            transaction_code=f"{transaction_code_prefix}-{uuid4().hex[:12].upper()}",
            idempotency_key=idempotency_key,
            transaction_type=transaction_type,
            direction=direction,
            status=WalletTransactionStatus.COMPLETED,
            amount=amount,
            balance_before=balance_before,
            balance_after=balance_after,
            reference_type=reference_type,
            reference_id=reference_id,
            description=description,
            metadata_json=metadata_json,
            created_at=now,
            updated_at=now,
        )
        self.wallet_transaction_repository.create(transaction)
        return transaction

    @staticmethod
    def _validate_amount(amount: Decimal) -> None:
        if amount <= Decimal("0"):
            raise BusinessValidationError("Wallet amount must be greater than 0.")

    @staticmethod
    def _validate_wallet_for_money_movement(wallet: Wallet) -> None:
        if not wallet.is_active:
            raise ConflictError("Wallet is not active.")

    def _get_idempotent_transaction(
        self,
        idempotency_key: str | None,
        *,
        expected_type: WalletTransactionType,
        wallet_id: UUID,
        order_id: UUID | None = None,
        legacy_expected_types: set[WalletTransactionType] | None = None,
    ) -> WalletTransaction | None:
        if not idempotency_key:
            return None

        existing_transaction = self.wallet_transaction_repository.get_by_idempotency_key(idempotency_key)
        if not existing_transaction:
            return None

        allowed_types = {expected_type, *(legacy_expected_types or set())}
        if existing_transaction.wallet_id != wallet_id or existing_transaction.transaction_type not in allowed_types:
            raise ConflictError("Idempotency key is already used for a different wallet operation.")
        if order_id and existing_transaction.order_id != order_id:
            raise ConflictError("Idempotency key is already used for a different wallet operation.")
        return existing_transaction
