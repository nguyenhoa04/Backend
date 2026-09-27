from uuid import UUID

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentAdminOrOperatorUserDep, CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.user import UserRole
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.order import OrderCreateFromCartRequest, OrderListResponse, OrderResponse
from app.services.order_service import OrderService
from app.repositories.session_repository import SessionRepository


router = APIRouter()


def _ensure_order_scope(order: OrderResponse, current_user: CurrentUserDep) -> None:
    if current_user.id != order.user_id and current_user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only access your own orders.")


@router.post(
    "/from-session",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create order from session",
    description="Create an order from a shopping session and final cart payload. One order is allowed per session by default.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def create_order_from_session(
    payload: OrderCreateFromCartRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrderResponse:
    service = OrderService(db)
    session = SessionRepository(db).get_by_id(payload.session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shopping session not found.")
    ensure_owner(
        owner_id=session.user_id,
        current_user=current_user,
        resource_name="shopping sessions",
    )
    idempotency_record = begin_idempotent_request(
        db,
        key=idempotency_key,
        method=request.method,
        path=request.url.path,
        body=payload,
    )
    if isinstance(idempotency_record, JSONResponse):
        return idempotency_record
    try:
        order = service.create_order_from_cart(payload, idempotency_key=idempotency_key)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    _ensure_order_scope(order, current_user)
    return complete_idempotent_request(
        db,
        idempotency_record,
        response_body=OrderResponse.model_validate(order),
        status_code=status.HTTP_201_CREATED,
    )


@router.get(
    "/me",
    response_model=OrderListResponse,
    summary="List current user's orders",
    description="List orders belonging to the authenticated user.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_my_orders(
    db: DBSessionDep,
    current_user: CurrentUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> OrderListResponse:
    service = OrderService(db)
    try:
        orders, total = service.list_orders_for_user(current_user.id, offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return OrderListResponse(items=orders, total=total, limit=limit, offset=offset)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get order by ID",
    description="Retrieve an order and its item snapshots by order UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_order_by_id(order_id: UUID, db: DBSessionDep, current_user: CurrentUserDep) -> OrderResponse:
    service = OrderService(db)
    try:
        order = service.get_order_by_id(order_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _ensure_order_scope(order, current_user)
    return order


@router.get(
    "",
    response_model=OrderListResponse,
    summary="List orders",
    description="List orders with simple pagination for demo and admin views.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_orders(
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> OrderListResponse:
    service = OrderService(db)
    try:
        orders, total = service.list_orders(offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return OrderListResponse(items=orders, total=total, limit=limit, offset=offset)


@router.get(
    "/by-session/{session_id}",
    response_model=OrderResponse,
    summary="Get order by session ID",
    description="Retrieve the order associated with a specific shopping session.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_order_by_session_id(session_id: UUID, db: DBSessionDep, current_user: CurrentUserDep) -> OrderResponse:
    service = OrderService(db)
    try:
        order = service.get_order_by_session_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    _ensure_order_scope(order, current_user)
    return order
