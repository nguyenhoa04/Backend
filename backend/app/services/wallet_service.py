from datetime import datetime, timedelta, timezone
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
        *,
        commit: bool = True,
        funding_source: str = "mock_topup",
        funding_reference: UUID | None = None,
    ) -> tuple[Wallet, WalletTransaction]:
        """With commit=False the API owns the single financial/idempotency commit."""
        try:
            result = self._topup_wallet(user_id, amount, description, idempotency_key,
                funding_source=funding_source, funding_reference=funding_reference)
            if commit:
                self.db.commit()
                self.publish_balance(user_id)
                self.publish_settlements(result[1])
            return result
        except Exception:
            if commit:
                self.db.rollback()
            raise

    def _topup_wallet(
        self, user_id: UUID, amount: Decimal, description: str | None, idempotency_key: str | None,
        *, funding_source: str = "mock_topup", funding_reference: UUID | None = None,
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
            if existing_transaction.amount != amount:
                raise ConflictError("Idempotency key is already used with a different top-up amount.")
            if funding_source == "payos_topup" and ((existing_transaction.metadata_json or {}).get("source") != funding_source
                    or existing_transaction.reference_id != funding_reference):
                raise ConflictError("PayOS funding reference does not match the committed credit.")
            return wallet, existing_transaction

        from app.services.debt_service import DebtService
        # The wallet lock also serializes checkout debt creation. Read/validate
        # debt before crediting, even when new debt creation has been disabled.
        allocations = DebtService(self.db).plan_for_topup(wallet, amount)
        repayment_enabled = bool(allocations) or settings.DEBT_SETTLEMENT_ENABLED
        if repayment_enabled:
            if not idempotency_key or len(idempotency_key) > 128:
                raise BusinessValidationError("Debt-aware top-ups require a stable idempotency key of at most 128 characters.")
            if wallet.currency == "VND":
                from app.services.debt_service import whole_vnd
                incoming = whole_vnd(amount)
                balance = whole_vnd(wallet.balance)
                if incoming + balance > 9999999999:
                    raise BusinessValidationError("Top-up exceeds the wallet ledger amount range.")

        metadata = {"source": funding_source}
        if repayment_enabled:
            metadata.update(debt_settlement_enabled=settings.DEBT_SETTLEMENT_ENABLED,
                            debt_repayment_enabled=True, debt_allocations=allocations)
        transaction = self.credit_wallet(
            wallet=wallet,
            amount=amount,
            transaction_type=WalletTransactionType.TOPUP,
            transaction_code_prefix="TOPUP",
            idempotency_key=idempotency_key,
            reference_type="payos_topup" if funding_source == "payos_topup" else "wallet_topup",
            reference_id=funding_reference if funding_source == "payos_topup" else wallet.id,
            description=description or "Mock wallet top-up",
            metadata_json=metadata,
        )
        if repayment_enabled:
            DebtService(self.db).repay_from_topup(wallet, transaction)
        return wallet, transaction

    def publish_balance(self, user_id: UUID) -> None:
        from app.services.session_balance_service import SessionBalanceService
        SessionBalanceService(self.db).publish_for_user_from_thread(user_id)

    def publish_settlements(self, topup: WalletTransaction) -> None:
        """Call only after commit; completed sessions also need repayment events."""
        import logging
        from sqlalchemy import select
        from app.models.debt import Debt
        from app.models.debt_repayment import DebtRepayment
        from app.services.session_lifecycle_service import SessionLifecycleService
        try:
            sessions = set(self.db.scalars(select(Debt.session_id)
                .join(DebtRepayment, DebtRepayment.debt_id == Debt.id)
                .join(WalletTransaction, WalletTransaction.id == DebtRepayment.wallet_transaction_id)
                .where(WalletTransaction.reference_id == topup.id, Debt.user_id == topup.user_id,
                       Debt.session_id.is_not(None))))
            for session_id in sessions:
                SessionLifecycleService(self.db).publish_from_thread(session_id)
        except Exception:
            logging.getLogger(__name__).exception("SETTLEMENT_BROADCAST failed topup=%s", topup.id)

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
        # Wallet locking serializes writers; monotonic timestamps make the last
        # balance deterministic even at equal clock ticks or after clock skew.
        latest = self.wallet_transaction_repository.get_latest_by_wallet_id(wallet.id)
        if latest is not None:
            previous = latest.created_at
            if previous.tzinfo is None:
                previous = previous.replace(tzinfo=timezone.utc)
            now = max(now, previous + timedelta(microseconds=1))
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
