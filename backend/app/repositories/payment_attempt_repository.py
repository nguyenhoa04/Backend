from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payment_attempt import PaymentAttempt


class PaymentAttemptRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, attempt: PaymentAttempt) -> PaymentAttempt:
        self.db.add(attempt)
        self.db.flush()
        return attempt

    def update(self, attempt: PaymentAttempt) -> PaymentAttempt:
        self.db.add(attempt)
        self.db.flush()
        return attempt

    def list_by_order_id(self, order_id: UUID) -> list[PaymentAttempt]:
        stmt = (
            select(PaymentAttempt)
            .where(PaymentAttempt.order_id == order_id)
            .order_by(PaymentAttempt.created_at.desc(), PaymentAttempt.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_by_idempotency_key(self, key: str) -> PaymentAttempt | None:
        return self.db.scalar(select(PaymentAttempt).where(PaymentAttempt.idempotency_key == key))
