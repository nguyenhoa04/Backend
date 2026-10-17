from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_token,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserStatus
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.schemas.auth import RegisterRequest
from app.services.user_service import UserService


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.user_service = UserService(db)
        self.refresh_token_repository = RefreshTokenRepository(db)

    def register(self, payload: RegisterRequest) -> tuple[User, str, str, datetime]:
        user = self.user_service.create_user(payload, commit=False)
        access_token, expires_at = self.create_access_token_for_user(user)
        refresh_token = self.create_refresh_token_for_user(user)
        self.db.commit()
        return user, access_token, refresh_token, expires_at

    def login(self, email: str, password: str) -> tuple[User, str, str, datetime] | None:
        user = self.user_service.authenticate_user(email, password)
        if not user or user.status != UserStatus.ACTIVE:
            return None
        access_token, expires_at = self.create_access_token_for_user(user)
        refresh_token = self.create_refresh_token_for_user(user)
        self.db.commit()
        return user, access_token, refresh_token, expires_at

    def refresh(self, raw_refresh_token: str) -> tuple[User, str, str, datetime] | None:
        refresh_token = self.refresh_token_repository.get_by_token_hash(hash_token(raw_refresh_token))
        if refresh_token is None or refresh_token.revoked_at is not None:
            return None
        if self._normalize_datetime(refresh_token.expires_at) <= datetime.now(timezone.utc):
            return None
        if refresh_token.user.status != UserStatus.ACTIVE:
            return None

        refresh_token.revoked_at = datetime.now(timezone.utc)
        self.refresh_token_repository.update(refresh_token)

        access_token, expires_at = self.create_access_token_for_user(refresh_token.user)
        new_refresh_token = self.create_refresh_token_for_user(refresh_token.user)
        self.db.commit()
        return refresh_token.user, access_token, new_refresh_token, expires_at

    def logout(self, raw_refresh_token: str) -> bool:
        refresh_token = self.refresh_token_repository.get_by_token_hash(hash_token(raw_refresh_token))
        if refresh_token is None or refresh_token.revoked_at is not None:
            return False
        refresh_token.revoked_at = datetime.now(timezone.utc)
        self.refresh_token_repository.update(refresh_token)
        self.db.commit()
        return True

    def create_access_token_for_user(self, user: User) -> tuple[str, datetime]:
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        token = create_access_token(
            str(user.id),
            expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
            additional_claims={"role": user.role.value},
        )
        return token, expires_at

    def create_refresh_token_for_user(self, user: User) -> str:
        raw_token = generate_refresh_token()
        refresh_token = RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
        try:
            self.refresh_token_repository.create(refresh_token)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Failed to create refresh token due to a database conflict.") from exc
        return raw_token

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
