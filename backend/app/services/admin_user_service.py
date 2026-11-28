from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.security import create_password_hash
from app.models.user import User, UserRole, UserStatus
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.admin_user import AdminUserCreateRequest, AdminUserUpdateRequest


class AdminUserService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.user_repository = UserRepository(db)
        self.refresh_token_repository = RefreshTokenRepository(db)

    def list_users(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        search: str | None = None,
        role: UserRole | None = None,
        status: UserStatus | None = None,
    ) -> tuple[list[User], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        users = self.user_repository.list_users(
            offset=offset,
            limit=limit,
            search=search,
            role=role,
            status=status,
        )
        total = self.user_repository.count_users(search=search, role=role, status=status)
        return users, total

    def get_user(self, user_id: UUID) -> User:
        user = self.user_repository.get_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found.")
        return user

    def create_user(self, payload: AdminUserCreateRequest) -> User:
        from app.services.account_consent_service import AccountConsentService
        from app.services.terms_document_service import TermsConsentError

        if AccountConsentService(self.db).effective_policy(lock=True) is not None:
            raise TermsConsentError(
                "ACCOUNT_SELF_REGISTRATION_REQUIRED",
                "Users must register themselves and provide their own account consent.",
            )
        self._ensure_unique_email(payload.email)
        self._ensure_unique_phone(payload.phone_number)
        user = User(
            email=str(payload.email),
            full_name=payload.full_name,
            phone_number=payload.phone_number,
            password_hash=create_password_hash(payload.password),
            role=payload.role,
            status=payload.status,
        )
        try:
            self.user_repository.create(user)
            self.db.commit()
            self.db.refresh(user)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("A user with this email or phone number already exists.") from exc
        return user

    def update_user(
        self,
        user_id: UUID,
        payload: AdminUserUpdateRequest,
        *,
        acting_admin: User,
    ) -> User:
        user = self.get_user(user_id)
        changes = payload.model_dump(exclude_unset=True)
        self._protect_acting_admin(user, changes, acting_admin=acting_admin)

        if "email" in changes and str(changes["email"]) != user.email:
            self._ensure_unique_email(str(changes["email"]), excluding_id=user.id)
        if "phone_number" in changes and changes["phone_number"] != user.phone_number:
            self._ensure_unique_phone(changes["phone_number"], excluding_id=user.id)

        new_password = changes.pop("new_password", None)
        should_revoke_tokens = new_password is not None or any(
            field in changes for field in ("role", "status")
        )
        for field, value in changes.items():
            setattr(user, field, str(value) if field == "email" else value)
        if new_password is not None:
            user.password_hash = create_password_hash(new_password)

        try:
            self.user_repository.update(user)
            if should_revoke_tokens:
                self.refresh_token_repository.revoke_active_for_user(
                    user.id,
                    revoked_at=datetime.now(timezone.utc),
                )
            self.db.commit()
            self.db.refresh(user)
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("User update conflicts with an existing email or phone number.") from exc
        return user

    @staticmethod
    def _protect_acting_admin(user: User, changes: dict, *, acting_admin: User) -> None:
        if user.id != acting_admin.id:
            return
        if changes.get("role", user.role) != UserRole.ADMIN:
            raise BusinessValidationError("You cannot remove your own admin role.")
        if changes.get("status", user.status) != UserStatus.ACTIVE:
            raise BusinessValidationError("You cannot deactivate or block your own admin account.")

    def _ensure_unique_email(self, email: str, *, excluding_id: UUID | None = None) -> None:
        existing = self.user_repository.get_by_email(email)
        if existing is not None and existing.id != excluding_id:
            raise ConflictError("A user with this email already exists.")

    def _ensure_unique_phone(
        self,
        phone_number: str | None,
        *,
        excluding_id: UUID | None = None,
    ) -> None:
        if phone_number is None:
            return
        existing = self.user_repository.get_by_phone_number(phone_number)
        if existing is not None and existing.id != excluding_id:
            raise ConflictError("A user with this phone number already exists.")
