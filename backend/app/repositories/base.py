from typing import Generic, TypeVar
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.base import Base


ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Shared persistence helpers. Repositories flush but never commit; services own the transaction."""

    model: type[ModelT]

    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, instance: ModelT) -> ModelT:
        return self._save(instance)

    def update(self, instance: ModelT) -> ModelT:
        return self._save(instance)

    def get_by_id(self, instance_id: UUID) -> ModelT | None:
        return self.db.get(self.model, instance_id)

    def _save(self, instance: ModelT) -> ModelT:
        self.db.add(instance)
        self.db.flush()
        self.db.refresh(instance)
        return instance
