from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app.models.wallet import Wallet
from app.repositories.base import BaseRepository


class WalletRepository(BaseRepository[Wallet]):
    model = Wallet

    def get_by_user_id(self, user_id: UUID) -> Wallet | None:
        stmt = select(Wallet).where(Wallet.user_id == user_id)
        return self.db.scalar(stmt)

    def get_by_user_id_for_update(self, user_id: UUID) -> Wallet | None:
        stmt = select(Wallet).where(Wallet.user_id == user_id).with_for_update()
        return self.db.scalar(stmt)

    def update_balance(self, wallet: Wallet, new_balance: Decimal) -> Wallet:
        wallet.balance = new_balance
        return self.update(wallet)
