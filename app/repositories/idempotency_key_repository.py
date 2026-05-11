from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.idempotency_key import IdempotencyKey


class IdempotencyKeyRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, idempotency_key: IdempotencyKey) -> IdempotencyKey:
        self.db.add(idempotency_key)
        self.db.flush()
        self.db.refresh(idempotency_key)
        return idempotency_key

    def get_by_key(self, key: str) -> IdempotencyKey | None:
        stmt = select(IdempotencyKey).where(IdempotencyKey.key == key)
        return self.db.scalar(stmt)

    def update(self, idempotency_key: IdempotencyKey) -> IdempotencyKey:
        self.db.add(idempotency_key)
        self.db.flush()
        self.db.refresh(idempotency_key)
        return idempotency_key
