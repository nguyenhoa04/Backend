from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.user import UserRole, UserStatus
from app.schemas.admin_user import (
    AdminUserCreateRequest,
    AdminUserListResponse,
    AdminUserUpdateRequest,
)
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.user import UserResponse
from app.services.admin_user_service import AdminUserService


router = APIRouter()


@router.get("", response_model=AdminUserListResponse, summary="List managed users")
def list_users(
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    role: UserRole | None = Query(default=None),
    account_status: UserStatus | None = Query(default=None, alias="status"),
) -> AdminUserListResponse:
    service = AdminUserService(db)
    try:
        users, total = service.list_users(
            offset=offset,
            limit=limit,
            search=search,
            role=role,
            status=account_status,
        )
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AdminUserListResponse(items=users, total=total, limit=limit, offset=offset)


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create managed user",
    responses={409: {"model": ErrorEnvelopeResponse}},
)
def create_user(
    payload: AdminUserCreateRequest,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> UserResponse:
    try:
        return AdminUserService(db).create_user(payload)
    except ConflictError as exc:
        from app.services.terms_document_service import TermsConsentError

        if isinstance(exc, TermsConsentError):
            db.rollback()
            raise
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{user_id}",
    response_model=UserResponse,
    summary="Get managed user",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_user(
    user_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> UserResponse:
    try:
        return AdminUserService(db).get_user(user_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch(
    "/{user_id}",
    response_model=UserResponse,
    summary="Update role, status, profile, or password",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
    },
)
def update_user(
    user_id: UUID,
    payload: AdminUserUpdateRequest,
    db: DBSessionDep,
    admin_user: CurrentAdminUserDep,
) -> UserResponse:
    try:
        return AdminUserService(db).update_user(
            user_id,
            payload,
            acting_admin=admin_user,
        )
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
