from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_access_token, verify_secret
from app.db.session import get_db
from app.models.cabinet import Cabinet
from app.models.user import User, UserRole, UserStatus
from app.repositories.cabinet_repository import CabinetRepository
from app.repositories.user_repository import UserRepository


DBSessionDep = Annotated[Session, Depends(get_db)]
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    db: DBSessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(str(payload["sub"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = UserRepository(db).get_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")
    if user.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is not active.")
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


def get_current_admin_or_operator_user(current_user: CurrentUserDep) -> User:
    if current_user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin or operator access is required.",
        )
    return current_user


CurrentAdminOrOperatorUserDep = Annotated[User, Depends(get_current_admin_or_operator_user)]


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

    if settings.ALLOW_LEGACY_SHARED_DEVICE_KEY:
        get_current_device_key(x_device_key)
        return None

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Cabinet-bound device authentication requires X-Device-Code and X-Device-Key headers.",
    )


CurrentDeviceCabinetDep = Annotated[Cabinet | None, Depends(get_current_device_cabinet)]
