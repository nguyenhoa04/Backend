from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.wallet_transaction import WalletTransaction, WalletTransactionType


class WalletTransactionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, transaction: WalletTransaction) -> WalletTransaction:
        self.db.add(transaction)
        self.db.flush()
        self.db.refresh(transaction)
        return transaction

    def get_by_order_and_type(self, order_id: UUID, transaction_type: WalletTransactionType) -> WalletTransaction | None:
        stmt = select(WalletTransaction).where(
            WalletTransaction.order_id == order_id,
            WalletTransaction.transaction_type == transaction_type,
        )
        return self.db.scalar(stmt)

    def get_purchase_by_order_id(self, order_id: UUID) -> WalletTransaction | None:
        stmt = select(WalletTransaction).where(
            WalletTransaction.order_id == order_id,
            WalletTransaction.transaction_type.in_(
                (WalletTransactionType.PURCHASE, WalletTransactionType.DEBIT)
            ),
        )
        return self.db.scalar(stmt)

    def get_by_idempotency_key(self, idempotency_key: str) -> WalletTransaction | None:
        stmt = select(WalletTransaction).where(WalletTransaction.idempotency_key == idempotency_key)
        return self.db.scalar(stmt)

    def get_latest_by_wallet_id(self, wallet_id: UUID) -> WalletTransaction | None:
        stmt = (
            select(WalletTransaction)
            .where(WalletTransaction.wallet_id == wallet_id)
            .order_by(WalletTransaction.created_at.desc(), WalletTransaction.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def list_by_wallet_id(
        self,
        wallet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[WalletTransaction]:
        stmt = (
            select(WalletTransaction)
            .where(WalletTransaction.wallet_id == wallet_id)
            .order_by(WalletTransaction.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
