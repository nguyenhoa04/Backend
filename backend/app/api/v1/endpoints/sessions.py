from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, status

from app.api.deps import CurrentDeviceCabinetDep, DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.session import (
    FinalizeCartRequest,
    FinalizeCartResponse,
    ShoppingSessionCancelRequest,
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
    return ShoppingSessionService(db).create_session_from_valid_token(payload)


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
    sessions, total = ShoppingSessionService(db).list_sessions(offset=offset, limit=limit)
    return ShoppingSessionListResponse(items=sessions, total=total, limit=limit, offset=offset)


@router.get(
    "/{session_id}",
    response_model=ShoppingSessionResponse,
    summary="Get shopping session by ID",
    description="Retrieve a shopping session by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_session_by_id(session_id: UUID, db: DBSessionDep) -> ShoppingSessionResponse:
    return ShoppingSessionService(db).get_session_by_id(session_id)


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
    try:
        order, session = ShoppingSessionService(db).finalize_cart_for_session(
            session_id,
            payload,
            device_cabinet_id=device_cabinet.id if device_cabinet else None,
            idempotency_key=idempotency_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return FinalizeCartResponse(
        message="Cart finalized successfully.",
        session=session,
        order=order,
    )


@router.post(
    "/{session_id}/cancel",
    response_model=ShoppingSessionResponse,
    summary="Cancel shopping session",
    description=(
        "Close an active session that will not be paid, for example when the door closed with nothing "
        "taken or the gateway restarted and lost the session. Any unpaid order for the session is "
        "cancelled as well. Sessions with a paid order cannot be cancelled; refund the order instead. "
        "Cancelling an already cancelled session returns it unchanged."
    ),
    responses={
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def cancel_session(
    session_id: UUID,
    payload: ShoppingSessionCancelRequest,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> ShoppingSessionResponse:
    return ShoppingSessionService(db).cancel_session(
        session_id,
        payload.reason,
        device_cabinet_id=device_cabinet.id if device_cabinet else None,
    )
