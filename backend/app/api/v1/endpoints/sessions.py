from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, status

from app.api.deps import CurrentDeviceCabinetDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.session import (
    FinalizeCartRequest,
    FinalizeCartResponse,
    ShoppingSessionCreate,
    ShoppingSessionListResponse,
    ShoppingSessionResponse,
)
from app.services.shopping_session_service import ShoppingSessionService


router = APIRouter()


@router.post(
    "/from-qr",
    response_model=ShoppingSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create shopping session from QR token",
    description="Validate a QR token and create a shopping session. This is the main entry point Raspberry Pi should call after scanning a QR token.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def create_session_from_qr(
    payload: ShoppingSessionCreate,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> ShoppingSessionResponse:
    if device_cabinet and payload.cabinet_code != device_cabinet.cabinet_code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Requested cabinet does not match the authenticated device cabinet.",
        )
    service = ShoppingSessionService(db)
    try:
        return service.create_session_from_valid_token(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "",
    response_model=ShoppingSessionListResponse,
    summary="List shopping sessions",
    description="List shopping sessions with simple pagination for admin and demo visibility.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_sessions(
    db: DBSessionDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> ShoppingSessionListResponse:
    service = ShoppingSessionService(db)
    try:
        sessions, total = service.list_sessions(offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ShoppingSessionListResponse(items=sessions, total=total, limit=limit, offset=offset)


@router.get(
    "/{session_id}",
    response_model=ShoppingSessionResponse,
    summary="Get shopping session by ID",
    description="Retrieve a shopping session by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_session_by_id(session_id: UUID, db: DBSessionDep) -> ShoppingSessionResponse:
    service = ShoppingSessionService(db)
    try:
        return service.get_session_by_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/{session_id}/finalize-cart",
    response_model=FinalizeCartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Finalize cart for session",
    description="Submit the final cart for a shopping session after the Raspberry Pi has reported `cart_ready`. This creates the order but does not execute payment.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def finalize_cart(
    session_id: UUID,
    payload: FinalizeCartRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> FinalizeCartResponse:
    service = ShoppingSessionService(db)
    try:
        order, session = service.finalize_cart_for_session(
            session_id,
            payload,
            device_cabinet_id=device_cabinet.id if device_cabinet else None,
            idempotency_key=idempotency_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (BusinessValidationError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return FinalizeCartResponse(
        message="Cart finalized successfully.",
        session=session,
        order=order,
    )
