from uuid import UUID

from sqlalchemy import select

from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
from app.repositories.base import BaseRepository


class WalletTransactionRepository(BaseRepository[WalletTransaction]):
    model = WalletTransaction

    def get_by_order_and_type(self, order_id: UUID, transaction_type: WalletTransactionType) -> WalletTransaction | None:
        stmt = select(WalletTransaction).where(
            WalletTransaction.order_id == order_id,
            WalletTransaction.transaction_type == transaction_type,
        )
        return self.db.scalar(stmt)

    def get_by_idempotency_key(self, idempotency_key: str) -> WalletTransaction | None:
        stmt = select(WalletTransaction).where(WalletTransaction.idempotency_key == idempotency_key)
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
