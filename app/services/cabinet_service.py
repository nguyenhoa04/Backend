from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.security import hash_secret
from app.models.cabinet import Cabinet
from app.repositories.cabinet_repository import CabinetRepository
from app.schemas.cabinet import CabinetCreateRequest


class CabinetService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)

    def create_cabinet(self, payload: CabinetCreateRequest) -> Cabinet:
        existing_cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if existing_cabinet:
            raise ConflictError("A cabinet with this cabinet code already exists.")

        resolved_device_code = payload.device_code or self._build_default_device_code(payload.cabinet_code)
        existing_device_code = self.cabinet_repository.get_by_device_code(resolved_device_code)
        if existing_device_code:
            raise ConflictError("A cabinet with this device code already exists.")

        cabinet = Cabinet(
            cabinet_code=payload.cabinet_code,
            name=payload.name,
            device_code=resolved_device_code,
            status=payload.status,
        )
        try:
            self.cabinet_repository.create(cabinet)
            self.db.commit()
            self.db.refresh(cabinet)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create cabinet due to a database conflict.") from exc
        return cabinet

    def get_cabinet_by_id(self, cabinet_id: UUID) -> Cabinet:
        cabinet = self.cabinet_repository.get_by_id(cabinet_id)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        return cabinet

    def get_cabinet_by_code(self, cabinet_code: str) -> Cabinet:
        cabinet = self.cabinet_repository.get_by_code(cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        return cabinet

    def list_cabinets(self, *, offset: int = 0, limit: int = 100) -> tuple[list[Cabinet], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        cabinets = self.cabinet_repository.list_all(offset=offset, limit=limit)
        return cabinets, len(cabinets)

    def rotate_device_credentials(self, cabinet_id: UUID) -> tuple[Cabinet, str]:
        cabinet = self.get_cabinet_by_id(cabinet_id)
        if not cabinet.device_code:
            cabinet.device_code = self._build_default_device_code(cabinet.cabinet_code)

        raw_device_key = self._generate_device_key()
        cabinet.device_api_key_hash = hash_secret(raw_device_key)

        try:
            self.cabinet_repository.update(cabinet)
            self.db.commit()
            self.db.refresh(cabinet)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to rotate device credentials due to a database conflict.") from exc
        return cabinet, raw_device_key

    @staticmethod
    def _build_default_device_code(cabinet_code: str) -> str:
        return f"PI-{cabinet_code}"

    @staticmethod
    def _generate_device_key() -> str:
        return token_urlsafe(24)
