from datetime import timedelta
from secrets import token_urlsafe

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
from app.core.utils import ensure_utc, utcnow
from app.models.cabinet import CabinetStatus
from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.models.user import UserStatus
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.locking import lock_and_refresh
from app.repositories.qr_access_repository import QrAccessRepository
from app.repositories.user_repository import UserRepository
from app.schemas.qr_access import QrAccessTokenCreate, QrAccessTokenValidateRequest


class QrAccessService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cabinet_repository = CabinetRepository(db)
        self.qr_access_repository = QrAccessRepository(db)
        self.user_repository = UserRepository(db)

    def generate_qr_token(self, payload: QrAccessTokenCreate) -> QrAccessToken:
        user = self.user_repository.get_by_id(payload.user_id)
        if not user:
            raise NotFoundError("User not found.")
        if user.status != UserStatus.ACTIVE:
            raise ConflictError("User is not allowed to access a cabinet.")

        cabinet = self.cabinet_repository.get_by_code(payload.cabinet_code)
        if not cabinet:
            raise NotFoundError("Cabinet not found.")
        if cabinet.status != CabinetStatus.ACTIVE:
            raise ConflictError("Cabinet is not available for QR access.")

        # Serialize generates per user so two quick taps cannot leave two valid tokens.
        lock_and_refresh(self.db, user)

        # The newest QR wins: any older unused token for this user and cabinet is revoked, so a
        # double tap, an app restart, or a failed scan never blocks the user until it expires.
        now = utcnow()
        for previous in self.qr_access_repository.list_valid_tokens_for_user_and_cabinet(user.id, cabinet.id):
            previous.status = (
                QrAccessTokenStatus.EXPIRED if ensure_utc(previous.expires_at) <= now else QrAccessTokenStatus.REVOKED
            )
            self.qr_access_repository.update(previous)

        qr_token = QrAccessToken(
            user_id=user.id,
            cabinet_id=cabinet.id,
            token=token_urlsafe(32),
            expires_at=now + timedelta(minutes=settings.QR_TOKEN_TTL_MINUTES),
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
        if qr_token.status == QrAccessTokenStatus.VALID:
            self.expire_token_if_needed(qr_token)
            if qr_token.status == QrAccessTokenStatus.EXPIRED:
                self.db.commit()
        return qr_token

    def expire_token_if_needed(self, qr_token: QrAccessToken) -> QrAccessToken:
        if qr_token.status == QrAccessTokenStatus.VALID and ensure_utc(qr_token.expires_at) <= utcnow():
            qr_token.status = QrAccessTokenStatus.EXPIRED
            self.qr_access_repository.update(qr_token)
        return qr_token

    def mark_token_used(self, qr_token: QrAccessToken) -> QrAccessToken:
        if qr_token.status != QrAccessTokenStatus.VALID:
            raise ConflictError("Only valid QR tokens can be marked as used.")
        qr_token.status = QrAccessTokenStatus.USED
        qr_token.used_at = utcnow()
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
