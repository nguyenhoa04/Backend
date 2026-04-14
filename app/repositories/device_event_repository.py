from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device_event import DeviceEvent, DeviceEventType


class DeviceEventRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, event: DeviceEvent) -> DeviceEvent:
        self.db.add(event)
        self.db.flush()
        self.db.refresh(event)
        return event

    def get_by_id(self, event_id: UUID) -> DeviceEvent | None:
        stmt = select(DeviceEvent).where(DeviceEvent.id == event_id)
        return self.db.scalar(stmt)

    def get_by_correlation_id(self, cabinet_id: UUID, correlation_id: str) -> DeviceEvent | None:
        stmt = select(DeviceEvent).where(
            DeviceEvent.cabinet_id == cabinet_id,
            DeviceEvent.correlation_id == correlation_id,
        )
        return self.db.scalar(stmt)

    def list_all(self, *, offset: int = 0, limit: int = 100) -> list[DeviceEvent]:
        stmt = select(DeviceEvent).order_by(DeviceEvent.created_at.desc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())

    def list_by_session_id(self, session_id: UUID, *, offset: int = 0, limit: int = 100) -> list[DeviceEvent]:
        stmt = (
            select(DeviceEvent)
            .where(DeviceEvent.session_id == session_id)
            .order_by(DeviceEvent.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def list_by_cabinet_id(self, cabinet_id: UUID, *, offset: int = 0, limit: int = 100) -> list[DeviceEvent]:
        stmt = (
            select(DeviceEvent)
            .where(DeviceEvent.cabinet_id == cabinet_id)
            .order_by(DeviceEvent.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def has_event_type_for_session(self, session_id: UUID, event_type: DeviceEventType) -> bool:
        stmt = select(DeviceEvent.id).where(
            DeviceEvent.session_id == session_id,
            DeviceEvent.event_type == event_type,
        )
        return self.db.scalar(stmt) is not None
