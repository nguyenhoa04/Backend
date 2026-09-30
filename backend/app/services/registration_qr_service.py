from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, TokenExpiredError, TokenRevokedError
from app.models.cabinet import CabinetStatus
from app.models.registration_qr_token import RegistrationQrToken, RegistrationQrTokenStatus
from app.repositories.registration_qr_repository import RegistrationQrRepository
from app.schemas.registration_qr import RegistrationQrValidateRequest


class RegistrationQrService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.registration_qr_repository = RegistrationQrRepository(db)

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    def expire_token_if_needed(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        if not registration_qr_token.expires_at:
            return registration_qr_token

        now = datetime.now(timezone.utc)
        expires_at = self._normalize_datetime(registration_qr_token.expires_at)
        if registration_qr_token.status == RegistrationQrTokenStatus.ACTIVE and expires_at <= now:
            registration_qr_token.status = RegistrationQrTokenStatus.EXPIRED
            self.registration_qr_repository.update(registration_qr_token)
        return registration_qr_token

    def increment_used_count(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        registration_qr_token.last_used_at = datetime.now(timezone.utc)
        updated = self.registration_qr_repository.increment_used_count(registration_qr_token)
        if updated.max_uses is not None and updated.used_count >= updated.max_uses:
            updated.status = RegistrationQrTokenStatus.REVOKED
            updated.revoked_at = updated.last_used_at
            updated = self.registration_qr_repository.update(updated)
        self.db.commit()
        self.db.refresh(updated)
        return updated

    def validate_registration_qr(self, payload: RegistrationQrValidateRequest) -> RegistrationQrToken:
        registration_qr_token = self.registration_qr_repository.get_by_token(payload.token)
        if not registration_qr_token:
            raise NotFoundError("Registration QR not found.")

        self.expire_token_if_needed(registration_qr_token)

        if registration_qr_token.status == RegistrationQrTokenStatus.EXPIRED:
            self.db.commit()
            raise TokenExpiredError("Registration QR has expired.")
        if registration_qr_token.status == RegistrationQrTokenStatus.REVOKED:
            raise TokenRevokedError("Registration QR has been revoked.")

        cabinet = registration_qr_token.cabinet
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for registration.")

        if payload.cabinet_code and payload.cabinet_code != cabinet.cabinet_code:
            raise ConflictError("Registration QR does not belong to this cabinet.")

        if registration_qr_token.max_uses is not None and registration_qr_token.used_count >= registration_qr_token.max_uses:
            raise ConflictError("Registration QR is no longer available.")

        return registration_qr_token

