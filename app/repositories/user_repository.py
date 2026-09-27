from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.user import User, UserRole, UserStatus


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, user: User) -> User:
        self.db.add(user)
        self.db.flush()
        self.db.refresh(user)
        return user

    def update(self, user: User) -> User:
        self.db.add(user)
        self.db.flush()
        return user

    def get_by_id(self, user_id: UUID) -> User | None:
        stmt = select(User).where(User.id == user_id)
        return self.db.scalar(stmt)

    def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        return self.db.scalar(stmt)

    def get_by_phone_number(self, phone_number: str) -> User | None:
        stmt = select(User).where(User.phone_number == phone_number)
        return self.db.scalar(stmt)

    def list_users(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        search: str | None = None,
        role: UserRole | None = None,
        status: UserStatus | None = None,
    ) -> list[User]:
        stmt = select(User)
        stmt = self._apply_filters(stmt, search=search, role=role, status=status)
        stmt = stmt.order_by(User.created_at.desc(), User.id.desc()).offset(offset).limit(limit)
        return list(self.db.scalars(stmt).all())

    def count_users(
        self,
        *,
        search: str | None = None,
        role: UserRole | None = None,
        status: UserStatus | None = None,
    ) -> int:
        stmt = select(func.count()).select_from(User)
        stmt = self._apply_filters(stmt, search=search, role=role, status=status)
        return int(self.db.scalar(stmt) or 0)

    @staticmethod
    def _apply_filters(
        stmt,
        *,
        search: str | None,
        role: UserRole | None,
        status: UserStatus | None,
    ):
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.email.ilike(pattern),
                    User.full_name.ilike(pattern),
                    User.phone_number.ilike(pattern),
                )
            )
        if role is not None:
            stmt = stmt.where(User.role == role)
        if status is not None:
            stmt = stmt.where(User.status == status)
        return stmt
