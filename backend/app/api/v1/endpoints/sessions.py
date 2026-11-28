from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentAdminOrOperatorUserDep, CurrentDeviceCabinetDep, CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner_or_staff
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request, recoverable_idempotency_record
from app.repositories.order_repository import OrderRepository
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError, UnlockValidationError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.session import (
    CurrentShoppingSessionResponse,
    FinalizeCartRequest,
    FinalizeCartResponse,
    OpenCabinetSessionRequest,
    OpenCabinetSessionResponse,
    RequestUnlockRequest,
    RequestUnlockResponse,
    SessionCartSnapshotListResponse,
    ShoppingSessionCreate,
    ShoppingSessionListResponse,
    ShoppingSessionResponse,
)
from app.services.shopping_session_service import ShoppingSessionService
from app.services.session_lifecycle_service import SessionLifecycleService
from app.schemas.session_lifecycle import SessionLifecycleResponse
from app.services.session_cart_snapshot_service import SessionCartSnapshotService
from app.schemas.session_finalization import SessionFinalRequest
from app.services.session_finalization_service import SessionFinalizationService
from app.schemas.session_balance import SessionBalanceResponse


router = APIRouter()


@router.get("/{session_id}/session-final", summary="Recover current verified settlement acknowledgment")
def current_session_final(session_id: UUID, db: DBSessionDep, device_cabinet: CurrentDeviceCabinetDep):
    if device_cabinet is None:
        raise HTTPException(status_code=401, detail="Cabinet-bound device authentication required.")
    try:
        return SessionFinalizationService(db).current_ack(session_id, cabinet_id=device_cabinet.id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{session_id}/balance", response_model=SessionBalanceResponse)
def get_session_balance(session_id: UUID, db: DBSessionDep, current_user: CurrentUserDep):
    from app.services.session_balance_service import SessionBalanceService
    try:
        session = ShoppingSessionService(db).get_session_by_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    ensure_owner_or_staff(owner_id=session.user_id, current_user=current_user, resource_name="shopping cart")
    return SessionBalanceService(db).get(session_id)


@router.post("/{session_id}/session-final", summary="Commit ordered, immutable edge finalization")
def session_final(session_id: UUID, payload: SessionFinalRequest, db: DBSessionDep,
                  device_cabinet: CurrentDeviceCabinetDep, request: Request,
                  idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    if idempotency_key is not None and idempotency_key != payload.final_event_id:
        raise HTTPException(status_code=409, detail="Idempotency-Key must equal final_event_id.")
    service = SessionFinalizationService(db)
    try:
        result = service.process(session_id, payload, cabinet_id=device_cabinet.id if device_cabinet else None)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    import math
    for name, header in (("final_http_send_started_at_unix_ms", "X-Pi-HTTP-Send-Started-Ms"),
                         ("session_final_committed_at_unix_ms", "X-Pi-Ledger-Committed-Ms")):
        try:
            value = float(request.headers[header])
            if math.isfinite(value): service.trace[name] = value
        except (KeyError, ValueError):
            pass
    SessionLifecycleService(db).publish_from_thread(session_id, trace=service.trace)
    return JSONResponse(status_code=202 if result["ack_state"] in {"AWAITING_EVENTS", "RETRYABLE_FAILURE"} else 200, content=result)


@router.post(
    "/open",
    response_model=OpenCabinetSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Open cabinet mock session",
    description="Mock endpoint for fixed-QR cabinet opening. It creates an active session without sending a real unlock command.",
    responses={
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def open_cabinet_session(
    payload: OpenCabinetSessionRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> OpenCabinetSessionResponse:
    service = ShoppingSessionService(db)
    try:
        session = service.open_cabinet_mock(cabinet_code=payload.cabinet_id, user_id=current_user.id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return OpenCabinetSessionResponse(
        session_id=session.id,
        cabinet_id=payload.cabinet_id,
        opened_at=session.opened_at,
        status=session.status,
    )


@router.post(
    "/request-unlock",
    response_model=RequestUnlockResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Request cabinet unlock via static QR",
    description=(
        "Static QR flow: user scan QR tĩnh dán trên tủ, app đọc cabinet_code rồi gọi endpoint này. "
        "Backend tạo session AUTHORIZED. Pi gateway polling sẽ phát hiện và gửi lệnh UNLOCK qua UART cho ESP32."
    ),
    responses={
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def request_cabinet_unlock(
    payload: RequestUnlockRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> RequestUnlockResponse:
    service = ShoppingSessionService(db)
    try:
        session = service.request_unlock_for_cabinet(payload.cabinet_code, current_user.id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return RequestUnlockResponse(
        session_id=session.id,
        session_code=session.session_code,
        cabinet_code=payload.cabinet_code,
        status=session.status,
        created_at=session.created_at,
    )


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
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ShoppingSessionResponse:
    if device_cabinet and payload.cabinet_code != device_cabinet.cabinet_code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Requested cabinet does not match the authenticated device cabinet.",
        )
    service = ShoppingSessionService(db)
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
        shopping_session = service.create_session_from_valid_token(payload)
    except UnlockValidationError as exc:
        db.rollback()
        return complete_idempotent_request(db, idempotency_record,
            response_body={"success": False, "detail": str(exc), "error": {
                "code": exc.code, "message": str(exc), "details": exc.details}},
            status_code=exc.status_code)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return complete_idempotent_request(
        db,
        idempotency_record,
        response_body=ShoppingSessionResponse.model_validate(shopping_session),
        status_code=status.HTTP_201_CREATED,
    )


@router.get(
    "",
    response_model=ShoppingSessionListResponse,
    summary="List shopping sessions",
    description="List shopping sessions with simple pagination for admin and demo visibility.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_sessions(
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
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
    "/me/current",
    response_model=CurrentShoppingSessionResponse,
    summary="Get current shopping session",
    description="Return the authenticated user's current active or pending checkout session, if one exists.",
    responses={401: {"model": ErrorEnvelopeResponse}},
)
def get_my_current_session(db: DBSessionDep, current_user: CurrentUserDep) -> CurrentShoppingSessionResponse:
    session = ShoppingSessionService(db).get_current_session_for_user(current_user.id)
    return CurrentShoppingSessionResponse(session=session)


@router.get(
    "/{session_id}",
    response_model=ShoppingSessionResponse,
    summary="Get shopping session by ID",
    description="Retrieve a shopping session by UUID.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_session_by_id(
    session_id: UUID,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> ShoppingSessionResponse:
    service = ShoppingSessionService(db)
    try:
        session = service.get_session_by_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    ensure_owner_or_staff(
        owner_id=session.user_id,
        current_user=current_user,
        resource_name="shopping sessions",
    )
    return session


@router.post(
    "/{session_id}/finalize-cart",
    response_model=FinalizeCartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Finalize cart for session",
    description="Finalize the reconciled cart after `cart_ready`, create its order, and optionally pay with the wallet when AUTO_PAY_ON_FINALIZE is enabled.",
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
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> FinalizeCartResponse:
    service = ShoppingSessionService(db)
    try:
        from app.services.session_reset_guard import ensure_session_not_reset
        ensure_session_not_reset(db, session_id, lock=False)
        session_to_finalize = service.get_session_by_id(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if device_cabinet is not None and session_to_finalize.cabinet_id != device_cabinet.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Shopping session does not belong to the authenticated device cabinet.",
        )
    recovery = recoverable_idempotency_record(db, key=idempotency_key, method=request.method,
                                             path=request.url.path, body=payload)
    committed_order = OrderRepository(db).get_by_session_id(session_id) if recovery else None
    if recovery and committed_order and committed_order.idempotency_key == idempotency_key:
        idempotency_record = recovery
        order, session = service.resume_committed_finalize(
            committed_order,
            on_lifecycle=lambda phase: SessionLifecycleService(db).publish_from_thread(session_id, phase),
        )
    else:
        idempotency_record = begin_idempotent_request(
            db, key=idempotency_key, method=request.method, path=request.url.path, body=payload,
        )
        if isinstance(idempotency_record, JSONResponse):
            return idempotency_record
        try:
            order, session = service.finalize_cart_for_session(
                session_id,
                payload,
                device_cabinet_id=device_cabinet.id if device_cabinet else None,
                idempotency_key=idempotency_key,
                on_lifecycle=lambda phase: SessionLifecycleService(db).publish_from_thread(session_id, phase),
            )
        except NotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except (BusinessValidationError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    response = FinalizeCartResponse(
        message="Cart finalized successfully.",
        session=session,
        order=order,
    )
    SessionLifecycleService(db).publish_from_thread(session_id)
    return complete_idempotent_request(
        db,
        idempotency_record,
        response_body=response,
        status_code=status.HTTP_201_CREATED,
    )


@router.get("/{session_id}/lifecycle", response_model=SessionLifecycleResponse)
def get_session_lifecycle(session_id: UUID, db: DBSessionDep, current_user: CurrentUserDep):
    try:
        snapshot = SessionLifecycleService(db).get(session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    ensure_owner_or_staff(owner_id=snapshot.session.user_id, current_user=current_user, resource_name="shopping session")
    return snapshot


@router.get(
    "/{session_id}/cart-snapshots",
    response_model=SessionCartSnapshotListResponse,
    summary="List cart snapshots for session",
    description="List persisted cart inference/finalization snapshots for audit and debugging.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        403: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_cart_snapshots_for_session(
    session_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> SessionCartSnapshotListResponse:
    try:
        items, total = SessionCartSnapshotService(db).list_by_session_id(session_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return SessionCartSnapshotListResponse(items=items, total=total, limit=limit, offset=offset)
