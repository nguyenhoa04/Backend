from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    TokenAlreadyUsedError,
    TokenExpiredError,
    TokenRevokedError,
)
from app.models.cabinet import CabinetStatus
from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.models.user import UserStatus
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.qr_access_repository import QrAccessRepository
from app.repositories.user_repository import UserRepository
from app.schemas.qr_access import QrAccessTokenCreate, QrAccessTokenValidateRequest
from app.services.state_machine import consume_qr_token, expire_qr_token


class QrAccessService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.qr_access_repository = QrAccessRepository(db)
        self.user_repository = UserRepository(db)

    def generate_qr_token(self, payload: QrAccessTokenCreate, *, user_id: UUID | None = None) -> QrAccessToken:
        resolved_user_id = user_id or payload.user_id
        if resolved_user_id is None:
            raise NotFoundError("User not found.")
        user = self.user_repository.get_by_id(resolved_user_id)
        if not user:
            raise NotFoundError("User not found.")
        if user.status != UserStatus.ACTIVE:
            raise ConflictError("User is not allowed to access a cabinet.")

        cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR access.")

        existing_token = self.qr_access_repository.get_active_token_for_user_and_cabinet(
            user_id=user.id,
            cabinet_id=cabinet.id,
        )
        if existing_token:
            self.expire_token_if_needed(existing_token)
            if existing_token.status == QrAccessTokenStatus.VALID:
                raise ConflictError("An active QR token already exists for this user and cabinet.")

        qr_token = QrAccessToken(
            user_id=user.id,
            cabinet_id=cabinet.id,
            token=token_urlsafe(32),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.QR_TOKEN_TTL_MINUTES),
        )
        try:
            self.qr_access_repository.create(qr_token)
            self.db.commit()
            self.db.refresh(qr_token)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create QR token due to a database conflict.") from exc
        return qr_token

    def get_token_by_token(self, token: str) -> QrAccessToken:
        qr_token = self.qr_access_repository.get_by_token(token)
        if not qr_token:
            raise NotFoundError("QR token not found.")
        self.expire_token_if_needed(qr_token)
        self.db.commit()
        self.db.refresh(qr_token)
        return qr_token

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    def expire_token_if_needed(self, qr_token: QrAccessToken) -> QrAccessToken:
        now = datetime.now(timezone.utc)
        expires_at = self._normalize_datetime(qr_token.expires_at)
        if qr_token.status == QrAccessTokenStatus.VALID and expires_at <= now:
            expire_qr_token(qr_token)
            self.qr_access_repository.update(qr_token)
        return qr_token

    def mark_token_used(self, qr_token: QrAccessToken) -> QrAccessToken:
        if qr_token.status != QrAccessTokenStatus.VALID:
            raise ConflictError("Only valid QR tokens can be marked as used.")
        consume_qr_token(qr_token)
        return self.qr_access_repository.update(qr_token)

    def validate_qr_token(self, payload: QrAccessTokenValidateRequest) -> QrAccessToken:
        cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR validation.")

        qr_token = self.qr_access_repository.get_by_token(payload.token)
        if not qr_token:
            raise NotFoundError("QR token not found.")

        self.expire_token_if_needed(qr_token)
        if qr_token.status == QrAccessTokenStatus.EXPIRED:
            self.db.commit()
            raise TokenExpiredError("QR token has expired.")
        if qr_token.status == QrAccessTokenStatus.USED:
            raise TokenAlreadyUsedError("QR token has already been used.")
        if qr_token.status == QrAccessTokenStatus.REVOKED:
            raise TokenRevokedError("QR token has been revoked.")
        if qr_token.cabinet_id != cabinet.id:
            raise ConflictError("QR token does not belong to this cabinet.")

        user = self.user_repository.get_by_id(qr_token.user_id)
        if not user:
            raise NotFoundError("User not found.")
        if user.status != UserStatus.ACTIVE:
            raise ConflictError("User is not allowed to access a cabinet.")
        return qr_token
