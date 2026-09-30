from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status

from app.models.user import User, UserRole


STAFF_ROLES = {UserRole.ADMIN, UserRole.OPERATOR}


def ensure_owner(
    *,
    owner_id: UUID,
    current_user: User,
    resource_name: str,
) -> None:
    if current_user.id != owner_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You can only manage your own {resource_name}.",
        )


def ensure_owner_or_staff(
    *,
    owner_id: UUID,
    current_user: User,
    resource_name: str,
) -> None:
    if current_user.id != owner_id and current_user.role not in STAFF_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You can only access your own {resource_name}.",
        )


def ensure_owner_or_admin(
    *,
    owner_id: UUID,
    current_user: User,
    resource_name: str,
) -> None:
    if current_user.id != owner_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You can only manage your own {resource_name}.",
        )
