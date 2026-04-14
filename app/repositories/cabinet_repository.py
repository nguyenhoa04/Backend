from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cabinet import Cabinet


class CabinetRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, cabinet: Cabinet) -> Cabinet:
        self.db.add(cabinet)
        self.db.flush()
        self.db.refresh(cabinet)
        return cabinet

    def update(self, cabinet: Cabinet) -> Cabinet:
        self.db.add(cabinet)
        self.db.flush()
        self.db.refresh(cabinet)
        return cabinet

    def get_by_id(self, cabinet_id: UUID) -> Cabinet | None:
        stmt = select(Cabinet).where(Cabinet.id == cabinet_id)
        return self.db.scalar(stmt)

    def get_by_code(self, cabinet_code: str) -> Cabinet | None:
        stmt = select(Cabinet).where(Cabinet.cabinet_code == cabinet_code)
        return self.db.scalar(stmt)

    def get_by_device_code(self, device_code: str) -> Cabinet | None:
        stmt = select(Cabinet).where(Cabinet.device_code == device_code)
        return self.db.scalar(stmt)

    def list_all(self, *, offset: int = 0, limit: int = 100) -> list[Cabinet]:
        stmt = select(Cabinet).order_by(Cabinet.created_at.desc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())
