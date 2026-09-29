from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.models.cabinet_refill_log import CabinetRefillLog
from app.models.cabinet_refill_log_item import CabinetRefillLogItem
from app.repositories.base import BaseRepository


class CabinetRefillRepository(BaseRepository[CabinetRefillLog]):
    model = CabinetRefillLog

    def create_log(self, refill_log: CabinetRefillLog) -> CabinetRefillLog:
        return self.create(refill_log)

    def create_log_items(self, items: list[CabinetRefillLogItem]) -> list[CabinetRefillLogItem]:
        self.db.add_all(items)
        self.db.flush()
        return items

    def list_logs_by_cabinet_id(
        self,
        cabinet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[CabinetRefillLog]:
        stmt = (
            select(CabinetRefillLog)
            .options(
                joinedload(CabinetRefillLog.admin_user),
                selectinload(CabinetRefillLog.items),
            )
            .where(CabinetRefillLog.cabinet_id == cabinet_id)
            .order_by(CabinetRefillLog.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).unique().all())
