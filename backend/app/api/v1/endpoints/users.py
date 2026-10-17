from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentAdminUserDep, CurrentUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError
from app.models.user import UserRole
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.user import UserCreateRequest, UserListResponse, UserLoginRequest, UserResponse
from app.services.user_service import UserService
from app.services.terms_document_service import TermsConsentError


router = APIRouter()


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create user",
    description="Create a new user account. This is typically the first backend step before wallet and QR access flows.",
    responses={409: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def create_user(payload: UserCreateRequest, db: DBSessionDep) -> UserResponse:
    service = UserService(db)
    try:
        return service.create_user(payload)
    except ConflictError as exc:
        if isinstance(exc, TermsConsentError):
            db.rollback()
            raise
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "",
    response_model=UserListResponse,
    summary="List users",
    description="List users with simple offset/limit pagination for admin and demo purposes.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_users(
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> UserListResponse:
    service = UserService(db)
    try:
        users, total = service.list_users(offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return UserListResponse(items=users, total=total, limit=limit, offset=offset)


@router.get(
    "/{user_id}",
    response_model=UserResponse,
    summary="Get user by ID",
    description="Retrieve a single user by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_user_by_id(user_id: UUID, db: DBSessionDep, current_user: CurrentUserDep) -> UserResponse:
    if current_user.id != user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only access your own user profile.")
    service = UserService(db)
    user = service.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


@router.post(
    "/login",
    response_model=UserResponse,
    summary="Login user",
    description="Deprecated compatibility endpoint. Use /auth/login for JWT authentication.",
    responses={401: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def login(payload: UserLoginRequest, db: DBSessionDep) -> UserResponse:
    # TODO: Replace this with JWT-based authentication for the mobile app.
    service = UserService(db)
    user = service.authenticate_user(payload.email, payload.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    return user
