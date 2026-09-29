from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.cabinet_refill_log import CabinetRefillLog
from app.models.cabinet_refill_log_item import CabinetRefillLogItem


class CabinetRefillRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_log(self, refill_log: CabinetRefillLog) -> CabinetRefillLog:
        self.db.add(refill_log)
        self.db.flush()
        self.db.refresh(refill_log)
        return refill_log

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
