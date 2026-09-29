from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import hash_secret, verify_secret
from app.core.utils import validate_pagination
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserCreateRequest


class UserService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.user_repository = UserRepository(db)

    def create_user(self, payload: UserCreateRequest) -> User:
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
            password_hash=hash_secret(payload.password),
        )
        self.user_repository.create(user)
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
        validate_pagination(offset, limit)
        users = self.user_repository.list_users(offset=offset, limit=limit)
        return users, len(users)

    def authenticate_user(self, email: str, password: str) -> User | None:
        user = self.user_repository.get_by_email(email)
        if not user:
            return None
        if not verify_secret(password, user.password_hash):
            return None
        return user
