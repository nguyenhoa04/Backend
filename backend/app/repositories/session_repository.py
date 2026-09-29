from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.repositories.base import BaseRepository


ACTIVE_SESSION_STATUSES = (
    ShoppingSessionStatus.CREATED,
    ShoppingSessionStatus.AUTHORIZED,
    ShoppingSessionStatus.UNLOCKED,
    ShoppingSessionStatus.SHOPPING,
    ShoppingSessionStatus.PENDING_CHECKOUT,
)


class SessionRepository(BaseRepository[ShoppingSession]):
    model = ShoppingSession

    def get_by_id(self, session_id: UUID) -> ShoppingSession | None:
        return self.db.get(ShoppingSession, session_id, options=[joinedload(ShoppingSession.cabinet)])

    def list_all(self, *, offset: int = 0, limit: int = 100) -> list[ShoppingSession]:
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .order_by(ShoppingSession.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def get_active_by_user_id(self, user_id: UUID) -> ShoppingSession | None:
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .where(
                ShoppingSession.user_id == user_id,
                ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES),
            )
            .order_by(ShoppingSession.created_at.desc())
        )
        return self.db.scalar(stmt)

    def get_active_by_cabinet_id(self, cabinet_id: UUID) -> ShoppingSession | None:
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .where(
                ShoppingSession.cabinet_id == cabinet_id,
                ShoppingSession.status.in_(ACTIVE_SESSION_STATUSES),
            )
            .order_by(ShoppingSession.created_at.desc())
        )
        return self.db.scalar(stmt)

    def get_by_qr_token_id(self, qr_token_id: UUID) -> ShoppingSession | None:
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .where(ShoppingSession.qr_token_id == qr_token_id)
        )
        return self.db.scalar(stmt)
