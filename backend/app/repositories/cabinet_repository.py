from sqlalchemy import select

from app.models.cabinet import Cabinet
from app.repositories.base import BaseRepository


class CabinetRepository(BaseRepository[Cabinet]):
    model = Cabinet

    def get_by_code(self, cabinet_code: str) -> Cabinet | None:
        stmt = select(Cabinet).where(Cabinet.cabinet_code == cabinet_code)
        return self.db.scalar(stmt)

    def get_by_device_code(self, device_code: str) -> Cabinet | None:
        stmt = select(Cabinet).where(Cabinet.device_code == device_code)
        return self.db.scalar(stmt)

    def list_all(self, *, offset: int = 0, limit: int = 100) -> list[Cabinet]:
        stmt = select(Cabinet).order_by(Cabinet.created_at.desc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())
