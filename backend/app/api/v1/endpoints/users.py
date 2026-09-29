from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.user import UserCreateRequest, UserListResponse, UserLoginRequest, UserResponse
from app.services.user_service import UserService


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
    return UserService(db).create_user(payload)


@router.get(
    "",
    response_model=UserListResponse,
    summary="List users",
    description="List users with simple offset/limit pagination for admin and demo purposes.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_users(
    db: DBSessionDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> UserListResponse:
    users, total = UserService(db).list_users(offset=offset, limit=limit)
    return UserListResponse(items=users, total=total, limit=limit, offset=offset)


@router.get(
    "/{user_id}",
    response_model=UserResponse,
    summary="Get user by ID",
    description="Retrieve a single user by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_user_by_id(user_id: UUID, db: DBSessionDep) -> UserResponse:
    return UserService(db).get_user_or_raise(user_id)


@router.post(
    "/login",
    response_model=UserResponse,
    summary="Login user",
    description="Basic demo login endpoint. Returns the user when credentials are valid. Intended to be replaced later with JWT authentication.",
    responses={401: {"model": ErrorEnvelopeResponse}, 422: {"model": ErrorEnvelopeResponse}},
)
def login(payload: UserLoginRequest, db: DBSessionDep) -> UserResponse:
    # TODO: Replace this with JWT-based authentication for the mobile app.
    user = UserService(db).authenticate_user(payload.email, payload.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    return user
