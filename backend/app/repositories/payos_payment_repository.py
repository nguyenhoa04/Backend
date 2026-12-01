from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payos_payment import PayosPayment, PayosPaymentStatus


OPEN_PAYOS_STATUSES = (
    PayosPaymentStatus.PENDING,
    PayosPaymentStatus.PROCESSING,
    PayosPaymentStatus.UNDERPAID,
)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class PayosPaymentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, payment: PayosPayment) -> PayosPayment:
        self.db.add(payment)
        self.db.flush()
        self.db.refresh(payment)
        return payment

    def update(self, payment: PayosPayment) -> PayosPayment:
        self.db.add(payment)
        self.db.flush()
        self.db.refresh(payment)
        return payment

    def get_by_order_code(self, payos_order_code: int) -> PayosPayment | None:
        stmt = select(PayosPayment).where(PayosPayment.payos_order_code == payos_order_code)
        return self.db.scalar(stmt)

    def get_latest_by_order_id(self, order_id: UUID) -> PayosPayment | None:
        stmt = (
            select(PayosPayment)
            .where(PayosPayment.order_id == order_id)
            .order_by(PayosPayment.created_at.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def get_fulfilled_by_order_id(self, order_id: UUID) -> PayosPayment | None:
        stmt = (
            select(PayosPayment)
            .where(
                PayosPayment.order_id == order_id,
                PayosPayment.fulfilled.is_(True),
            )
            .order_by(PayosPayment.paid_at.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)

    def get_current_by_order_id(self, order_id: UUID) -> PayosPayment | None:
        fulfilled = self.get_fulfilled_by_order_id(order_id)
        if fulfilled:
            return fulfilled
        return self.get_latest_by_order_id(order_id)

    def order_code_exists(self, payos_order_code: int) -> bool:
        stmt = select(PayosPayment.id).where(PayosPayment.payos_order_code == payos_order_code)
        return self.db.scalar(stmt) is not None

    def has_open_payment(self, order_id: UUID, *, now: datetime | None = None) -> bool:
        # Local expiry cannot prove the provider has not already received funds.
        # Resolve through a signed status response or confirmed cancellation.
        stmt = select(PayosPayment.id).where(
            PayosPayment.order_id == order_id,
            PayosPayment.status.not_in((PayosPaymentStatus.CANCELLED, PayosPaymentStatus.EXPIRED)),
        ).limit(1)
        return self.db.scalar(stmt) is not None
