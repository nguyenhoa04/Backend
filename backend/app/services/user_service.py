from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.core.security import create_password_hash, verify_password
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserCreateRequest


class UserService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.user_repository = UserRepository(db)

    def create_user(self, payload: UserCreateRequest, *, commit: bool = True) -> User:
        from app.services.account_consent_service import AccountConsentService

        account_consent = AccountConsentService(self.db)
        from app.core.config import settings
        from app.services.academic_demo_service import AcademicDemoService
        from app.services.terms_document_service import TermsConsentError
        demo_service = AcademicDemoService(self.db)
        demo_decisions = demo_service.prepare(payload.demo_acknowledgements)
        if settings.ACADEMIC_DEMO_MODE and (payload.account_consents is not None or
                payload.terms_version is not None or payload.displayed_content_hash is not None):
            raise TermsConsentError("DEMO_OFFICIAL_CONSENT_FORBIDDEN", "Use separate demo acknowledgements, not official consent.")
        account_decisions = [] if settings.ACADEMIC_DEMO_MODE else account_consent.prepare_registration(payload.account_consents)
        proof = None
        if payload.terms_version is not None or payload.displayed_content_hash is not None:
            from app.services.terms_acceptance_service import TermsAcceptanceService
            proof = TermsAcceptanceService(self.db).prepare(payload.terms_version, payload.displayed_content_hash)
            # Lock policy before creating the user; no fetch under this lock.
            TermsAcceptanceService(self.db).registry.lock_policy()
        existing_user = self.user_repository.get_by_email(payload.email)
        if existing_user:
            raise ConflictError("A user with this email already exists.")

        if payload.phone_number:
            existing_phone = self.user_repository.get_by_phone_number(payload.phone_number)
            if existing_phone:
                raise ConflictError("A user with this phone number already exists.")

        user = User(
            email=payload.email,
            full_name=payload.full_name,
            phone_number=payload.phone_number,
            password_hash=create_password_hash(payload.password),
        )
        self.user_repository.create(user)
        if payload.terms_version is not None:
            from app.services.terms_acceptance_service import TermsAcceptanceService
            TermsAcceptanceService(self.db).record(
                user.id, payload.terms_version, source="registration", commit=False,
                displayed_content_hash=payload.displayed_content_hash, verified=proof,
            )
        account_consent.record(user.id, account_decisions)
        demo_service.record(user.id, demo_decisions)
        if commit:
            self.db.commit()
            self.db.refresh(user)
        return user

    def get_user_by_id(self, user_id: UUID) -> User | None:
        return self.user_repository.get_by_id(user_id)

    def get_user_or_raise(self, user_id: UUID) -> User:
        user = self.user_repository.get_by_id(user_id)
        if not user:
            raise NotFoundError("User not found.")
        return user

    def list_users(self, *, offset: int = 0, limit: int = 100) -> tuple[list[User], int]:
        if offset < 0:
            raise BusinessValidationError("Offset must be greater than or equal to 0.")
        if limit < 1 or limit > 100:
            raise BusinessValidationError("Limit must be between 1 and 100.")
        users = self.user_repository.list_users(offset=offset, limit=limit)
        return users, self.user_repository.count_users()

    def authenticate_user(self, email: str, password: str) -> User | None:
        user = self.user_repository.get_by_email(email)
        if not user:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user
