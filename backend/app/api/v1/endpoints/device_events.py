from uuid import UUID
import time
import math

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentAdminOrOperatorUserDep, CurrentDeviceCabinetDep, DBSessionDep
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request, recoverable_idempotency_record
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.device_event import DeviceEventCreate, DeviceEventListResponse, DeviceEventResponse
from app.services.device_event_service import DeviceEventService
from app.services.session_lifecycle_service import SessionLifecycleService
from app.services.session_cart_realtime import session_cart_realtime


router = APIRouter()


@router.post(
    "",
    response_model=DeviceEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create device event",
    description="Accept a Raspberry Pi or device event, persist it, and apply safe shopping session state transitions when the event is session-bound.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
async def create_device_event(
    payload: DeviceEventCreate,
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DeviceEventResponse:
    started = time.monotonic()
    received_at = time.time() * 1000
    if device_cabinet and payload.cabinet_id != device_cabinet.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Requested cabinet does not match the authenticated device cabinet.",
        )
    if device_cabinet and payload.device_code != device_cabinet.device_code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Event device code does not match the authenticated device.",
        )
    if payload.session_id:
        from app.services.session_reset_guard import ensure_session_not_reset
        try:
            ensure_session_not_reset(db, payload.session_id)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    service = DeviceEventService(db)
    try:
        idempotency_record = begin_idempotent_request(
            db, key=idempotency_key, method=request.method, path=request.url.path, body=payload,
        )
    except HTTPException as exc:
        # A restart after the event/cart commit but before HTTP completion has
        # durable proof of effect; recover only the exact matching request.
        idempotency_record = recoverable_idempotency_record(
            db, key=idempotency_key, method=request.method, path=request.url.path, body=payload,
        ) if exc.status_code == 409 else None
        existing = service.device_event_repository.get_by_correlation_id(payload.cabinet_id, payload.correlation_id) if payload.correlation_id else None
        if idempotency_record is None or existing is None:
            raise
    if isinstance(idempotency_record, JSONResponse):
        return idempotency_record
    try:
        event = service.create_device_event(payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    committed_at = service.cart_committed_at_unix_ms or time.time() * 1000
    if payload.event_type.value == "product_interaction" and payload.session_id and service.product_cart_ready:
        from app.services.session_cart_service import SessionCartService
        from app.services.temp_cart_telemetry_store import temp_cart_telemetry_store

        snapshot = SessionCartService(db).get_response(payload.session_id)
        if snapshot is not None:
            # REST/WS reconnect must not prefer a cached pre-interaction cart
            # while the matching Pi snapshot is still in transit.
            temp_cart_telemetry_store.clear_session(payload.session_id)
            raw_trace = ((payload.payload_json or {}).get("evidence") or {}).get("latency_trace")
            trace = {key: value for key, value in raw_trace.items()
                     if type(value) in {int, float} and math.isfinite(value)} if isinstance(raw_trace, dict) else {}
            trace.update(event_id=(payload.payload_json or {}).get("event_id") or payload.correlation_id,
                         duplicate=service.duplicate,
                         onset_id=(payload.payload_json or {}).get("onset_id"),
                         weight_event_id=((payload.payload_json or {}).get("evidence") or {}).get("weight_event_id"),
                         interaction_group_id=(payload.payload_json or {}).get("interaction_group_id"),
                         backend_received_at_unix_ms=received_at, backend_cart_committed_at_unix_ms=committed_at,
                         backend_received_at_monotonic_ms=started * 1000,
                         backend_cart_committed_at_monotonic_ms=service.cart_committed_at_monotonic_ms or time.monotonic() * 1000,
                         backend_ms=(time.monotonic() - started) * 1000)
            fusion_at = trace.get("fusion_confirmed_at_unix_ms")
            if isinstance(fusion_at, (int, float)):
                trace["fusion_to_backend_ms"] = committed_at - fusion_at
            for name, header in (("http_send_started_at_unix_ms", "X-Pi-HTTP-Send-Started-Ms"),
                                 ("ledger_committed_at_unix_ms", "X-Pi-Ledger-Committed-Ms"),
                                 ("outbox_queued_at_unix_ms", "X-Pi-Outbox-Queued-Ms")):
                try:
                    value = float(request.headers[header])
                    if math.isfinite(value):
                        trace[name] = value
                except (KeyError, ValueError):
                    pass
            await session_cart_realtime.broadcast(snapshot, trace=trace)
            from app.services.session_balance_service import SessionBalanceService
            await session_cart_realtime.broadcast_balance(SessionBalanceService(db).get(payload.session_id))
    elif payload.session_id and payload.event_type.value != "product_interaction":
        lifecycle = SessionLifecycleService(db).get(payload.session_id)
        if payload.event_type.value == "checkout_started":
            lifecycle.trace = (payload.payload_json or {}).get("trace") or {}
            try:
                sent = float(request.headers["X-Pi-HTTP-Send-Started-Ms"])
                if math.isfinite(sent): lifecycle.trace["checkout_started_sent_at_unix_ms"] = sent
            except (KeyError, ValueError):
                pass
        await session_cart_realtime.broadcast_lifecycle(lifecycle)
    return complete_idempotent_request(
        db,
        idempotency_record,
        response_body=DeviceEventResponse.model_validate(event),
        status_code=status.HTTP_201_CREATED,
    )


@router.get(
    "",
    response_model=DeviceEventListResponse,
    summary="List device events",
    description="List all device events with simple pagination for debugging and demo monitoring.",
    responses={400: {"model": ErrorEnvelopeResponse}},
)
def list_device_events(
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> DeviceEventListResponse:
    service = DeviceEventService(db)
    try:
        events, total = service.list_device_events(offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return DeviceEventListResponse(items=events, total=total, limit=limit, offset=offset)


@router.get(
    "/sessions/{session_id}",
    response_model=DeviceEventListResponse,
    summary="List device events for session",
    description="List device events associated with a specific shopping session.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def list_device_events_for_session(
    session_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> DeviceEventListResponse:
    service = DeviceEventService(db)
    try:
        events, total = service.list_events_for_session(session_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return DeviceEventListResponse(items=events, total=total, limit=limit, offset=offset)


@router.get(
    "/cabinets/{cabinet_id}",
    response_model=DeviceEventListResponse,
    summary="List device events for cabinet",
    description="List device events associated with a specific cabinet.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def list_device_events_for_cabinet(
    cabinet_id: UUID,
    db: DBSessionDep,
    _: CurrentAdminOrOperatorUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> DeviceEventListResponse:
    service = DeviceEventService(db)
    try:
        events, total = service.list_events_for_cabinet(cabinet_id, offset=offset, limit=limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return DeviceEventListResponse(items=events, total=total, limit=limit, offset=offset)
