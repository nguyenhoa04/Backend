from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction


class WalletRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_user_id(self, user_id: UUID) -> Wallet | None:
        stmt = select(Wallet).where(Wallet.user_id == user_id)
        return self.db.scalar(stmt)

    def get_by_user_id_for_update(self, user_id: UUID) -> Wallet | None:
        if self.db.get_bind().dialect.name == "sqlite":
            from sqlalchemy import update
            self.db.execute(update(Wallet).where(Wallet.user_id == user_id)
                            .values(id=Wallet.id, updated_at=Wallet.updated_at).execution_options(synchronize_session=False))
        stmt = select(Wallet).where(Wallet.user_id == user_id).with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(stmt)

    def create(self, wallet: Wallet) -> Wallet:
        self.db.add(wallet)
        self.db.flush()
        self.db.refresh(wallet)
        return wallet

    def get_by_id(self, wallet_id: UUID) -> Wallet | None:
        stmt = select(Wallet).where(Wallet.id == wallet_id)
        return self.db.scalar(stmt)

    def list_all(self) -> list[Wallet]:
        stmt = select(Wallet).order_by(Wallet.created_at.asc(), Wallet.id.asc())
        return list(self.db.scalars(stmt).all())

    def update_balance(self, wallet: Wallet, new_balance: Decimal) -> Wallet:
        wallet.balance = new_balance
        self.db.add(wallet)
        self.db.flush()
        self.db.refresh(wallet)
        return wallet
