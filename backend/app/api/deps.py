from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import verify_secret
from app.db.session import SessionLocal
from app.models.cabinet import Cabinet
from app.models.user import User, UserRole
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.user_repository import UserRepository


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DBSessionDep = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DBSessionDep,
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> User:
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-User-Id header.",
        )

    try:
        user_id = UUID(x_user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-User-Id header.",
        ) from exc

    user = UserRepository(db).get_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def get_current_admin_user(current_user: CurrentUserDep) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access is required.",
        )
    return current_user


CurrentAdminUserDep = Annotated[User, Depends(get_current_admin_user)]


def get_current_device_key(
    x_device_key: Annotated[str | None, Header(alias="X-Device-Key")] = None,
) -> str:
    if not x_device_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Device-Key header.",
        )
    if x_device_key != settings.PI_SHARED_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid device API key.",
        )
    return x_device_key


CurrentDeviceKeyDep = Annotated[str, Depends(get_current_device_key)]


def get_current_device_cabinet(
    db: DBSessionDep,
    x_device_code: Annotated[str | None, Header(alias="X-Device-Code")] = None,
    x_device_key: Annotated[str | None, Header(alias="X-Device-Key")] = None,
) -> Cabinet | None:
    if x_device_code:
        if not x_device_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing X-Device-Key header.",
            )

        cabinet = CabinetRepository(db).get_by_device_code(x_device_code)
        if not cabinet or not cabinet.device_api_key_hash:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid device credentials.",
            )
        if not verify_secret(x_device_key, cabinet.device_api_key_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid device credentials.",
            )
        return cabinet

    get_current_device_key(x_device_key)
    return None


CurrentDeviceCabinetDep = Annotated[Cabinet | None, Depends(get_current_device_cabinet)]
