from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.order import OrderCreateFromCartRequest, OrderListResponse, OrderResponse
from app.services.order_service import OrderService


router = APIRouter()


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
def create_order_from_session(payload: OrderCreateFromCartRequest, db: DBSessionDep) -> OrderResponse:
    service = OrderService(db)
    try:
        return service.create_order_from_cart(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get order by ID",
    description="Retrieve an order and its item snapshots by order UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_order_by_id(order_id: UUID, db: DBSessionDep) -> OrderResponse:
    service = OrderService(db)
    try:
        return service.get_order_by_id(order_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "",
    response_model=OrderListResponse,
    summary="List orders",
    description="List orders with simple pagination for demo and admin views.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_orders(
    db: DBSessionDep,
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
def get_order_by_session_id(session_id: UUID, db: DBSessionDep) -> OrderResponse:
    service = OrderService(db)
    try:
        return service.get_order_by_session_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
