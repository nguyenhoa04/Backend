from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus


ACTIVE_SESSION_STATUSES = (
    ShoppingSessionStatus.ACTIVE,
    ShoppingSessionStatus.CREATED,
    ShoppingSessionStatus.AUTHORIZED,
    ShoppingSessionStatus.UNLOCKED,
    ShoppingSessionStatus.SHOPPING,
    ShoppingSessionStatus.PENDING_CHECKOUT,
    ShoppingSessionStatus.RESET_PENDING,
)


class SessionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, session: ShoppingSession) -> ShoppingSession:
        self.db.add(session)
        self.db.flush()
        self.db.refresh(session)
        return session

    def get_by_id(self, session_id: UUID) -> ShoppingSession | None:
        stmt = (
            select(ShoppingSession)
            .options(
                selectinload(ShoppingSession.order),
                selectinload(ShoppingSession.device_events),
                joinedload(ShoppingSession.cabinet),
                joinedload(ShoppingSession.qr_access_token),
            )
            .where(ShoppingSession.id == session_id)
        )
        return self.db.scalar(stmt)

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

    def get_authorized_by_cabinet_id(self, cabinet_id: UUID, *, for_update: bool = False) -> ShoppingSession | None:
        """Trả về session AUTHORIZED (chờ Pi unlock) của cabinet này, nếu có."""
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .where(
                ShoppingSession.cabinet_id == cabinet_id,
                ShoppingSession.status == ShoppingSessionStatus.AUTHORIZED,
            )
            .order_by(ShoppingSession.created_at.asc())
        )
        if for_update:
            stmt = stmt.with_for_update(of=ShoppingSession).execution_options(populate_existing=True)
        return self.db.scalar(stmt)

    def get_by_qr_token_id(self, qr_token_id: UUID) -> ShoppingSession | None:
        stmt = (
            select(ShoppingSession)
            .options(joinedload(ShoppingSession.cabinet))
            .where(ShoppingSession.qr_token_id == qr_token_id)
        )
        return self.db.scalar(stmt)

    def update(self, session: ShoppingSession) -> ShoppingSession:
        self.db.add(session)
        self.db.flush()
        self.db.refresh(session)
        return session

    def create_order(self, order: Order) -> Order:
        self.db.add(order)
        self.db.flush()
        self.db.refresh(order)
        return order

    def create_order_items(self, items: list[OrderItem]) -> list[OrderItem]:
        self.db.add_all(items)
        self.db.flush()
        return items
