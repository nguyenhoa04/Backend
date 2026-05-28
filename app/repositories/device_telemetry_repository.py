from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device_telemetry_raw import DeviceTelemetryRaw


class DeviceTelemetryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, telemetry: DeviceTelemetryRaw) -> DeviceTelemetryRaw:
        self.db.add(telemetry)
        self.db.flush()
        self.db.refresh(telemetry)
        return telemetry

    def list_by_session_id(
        self,
        session_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[DeviceTelemetryRaw]:
        stmt = (
            select(DeviceTelemetryRaw)
            .where(DeviceTelemetryRaw.session_id == session_id)
            .order_by(DeviceTelemetryRaw.received_at_backend.desc(), DeviceTelemetryRaw.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def list_by_cabinet_id(
        self,
        cabinet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[DeviceTelemetryRaw]:
        stmt = (
            select(DeviceTelemetryRaw)
            .where(DeviceTelemetryRaw.cabinet_id == cabinet_id)
            .order_by(DeviceTelemetryRaw.received_at_backend.desc(), DeviceTelemetryRaw.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
