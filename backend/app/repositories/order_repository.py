from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.models.order import Order
from app.repositories.base import BaseRepository


class OrderRepository(BaseRepository[Order]):
    model = Order

    def get_by_id(self, order_id: UUID) -> Order | None:
        stmt = (
            select(Order)
            .options(
                selectinload(Order.items),
                joinedload(Order.shopping_session),
            )
            .where(Order.id == order_id)
        )
        return self.db.scalar(stmt)

    def get_by_session_id(self, session_id: UUID) -> Order | None:
        stmt = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.session_id == session_id)
        )
        return self.db.scalar(stmt)

    def get_by_idempotency_key(self, idempotency_key: str) -> Order | None:
        stmt = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.idempotency_key == idempotency_key)
        )
        return self.db.scalar(stmt)

    def list_all(self, *, offset: int = 0, limit: int = 100) -> list[Order]:
        stmt = (
            select(Order)
            .options(selectinload(Order.items))
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
