from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.order import Order
from app.services.transaction_lock import lock_row


class OrderRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, order: Order) -> Order:
        self.db.add(order)
        self.db.flush()
        self.db.refresh(order)
        return order

    def update(self, order: Order) -> Order:
        self.db.add(order)
        self.db.flush()
        self.db.refresh(order)
        return order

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

    def get_by_id_for_update(self, order_id: UUID) -> Order | None:
        lock_row(self.db, Order, order_id)
        stmt = (
            select(Order)
            .options(
                selectinload(Order.items),
                joinedload(Order.shopping_session),
            )
            .where(Order.id == order_id)
            .with_for_update(of=Order)
            .execution_options(populate_existing=True)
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

    def list_by_user_id(self, user_id: UUID, *, offset: int = 0, limit: int = 100) -> list[Order]:
        stmt = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user_id)
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
