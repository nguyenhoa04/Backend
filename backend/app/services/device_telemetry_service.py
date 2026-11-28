from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.device_telemetry_repository import DeviceTelemetryRepository
from app.repositories.session_repository import SessionRepository
from app.schemas.device_telemetry import HardwareStatusTelemetryRequest, WeightTelemetryRequest


class DeviceTelemetryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.session_repository = SessionRepository(db)
        self.device_telemetry_repository = DeviceTelemetryRepository(db)

    def persist_weight(
        self,
        *,
        cabinet_id: UUID,
        payload: WeightTelemetryRequest,
    ) -> DeviceTelemetryRaw:
        self._validate_cabinet_and_session(cabinet_id, payload.session_id)
        raw_value = self._decimal_or_none(payload.current_weight_g)
        normalized_value = self._decimal_or_none(payload.stable_weight_g)
        return self._create_raw(
            cabinet_id=cabinet_id,
            session_id=payload.session_id,
            sensor_type="weight",
            raw_value=raw_value,
            normalized_value=normalized_value,
            payload_json=jsonable_encoder(payload),
            occurred_at_device=payload.device_timestamp,
        )

    def persist_hardware_status(
        self,
        *,
        cabinet_id: UUID,
        payload: HardwareStatusTelemetryRequest,
    ) -> DeviceTelemetryRaw:
        self._validate_cabinet_and_session(cabinet_id, payload.session_id)
        return self._create_raw(
            cabinet_id=cabinet_id,
            session_id=payload.session_id,
            sensor_type="hardware_status",
            raw_value=self._decimal_or_none(payload.current_weight_g),
            normalized_value=self._decimal_or_none(payload.stable_weight_g),
            payload_json=jsonable_encoder(payload),
            occurred_at_device=payload.device_timestamp,
        )

    def list_by_session_id(
        self,
        session_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[list[DeviceTelemetryRaw], int]:
        self._validate_pagination(offset, limit)
        session = self.session_repository.get_by_id(session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        telemetry = self.device_telemetry_repository.list_by_session_id(session_id, offset=offset, limit=limit)
        return telemetry, len(telemetry)

    def list_by_cabinet_id(
        self,
        cabinet_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[list[DeviceTelemetryRaw], int]:
        self._validate_pagination(offset, limit)
        cabinet = self.cabinet_repository.get_by_id(cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        telemetry = self.device_telemetry_repository.list_by_cabinet_id(cabinet_id, offset=offset, limit=limit)
        return telemetry, len(telemetry)

    def _validate_cabinet_and_session(self, cabinet_id: UUID, session_id: UUID | None) -> None:
        cabinet = self.cabinet_repository.get_by_id(cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if session_id is None:
            return
        from app.services.session_reset_guard import ensure_session_not_reset
        session = ensure_session_not_reset(self.db, session_id)
        if not session:
            raise NotFoundError("Shopping session not found.")
        if session.cabinet_id != cabinet_id:
            raise ConflictError("Shopping session does not belong to this cabinet.")

    def _create_raw(
        self,
        *,
        cabinet_id: UUID,
        session_id: UUID | None,
        sensor_type: str,
        raw_value: Decimal | None,
        normalized_value: Decimal | None,
        payload_json: dict,
        occurred_at_device: datetime | None,
    ) -> DeviceTelemetryRaw:
        now = datetime.now(timezone.utc)
        telemetry = DeviceTelemetryRaw(
            cabinet_id=cabinet_id,
            session_id=session_id,
            sensor_type=sensor_type,
            raw_value=raw_value,
            normalized_value=normalized_value,
            payload_json=payload_json,
            occurred_at_device=occurred_at_device,
            received_at_backend=now,
            created_at=now,
        )
        try:
            self.device_telemetry_repository.create(telemetry)
            self.db.commit()
            self.db.refresh(telemetry)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to persist device telemetry due to a database conflict.") from exc
        return telemetry

    @staticmethod
    def _decimal_or_none(value: float | int | Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return Decimal(str(value))

    @staticmethod
    def _validate_pagination(offset: int, limit: int) -> None:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
