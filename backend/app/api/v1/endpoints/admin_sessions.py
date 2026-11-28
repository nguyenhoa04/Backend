from uuid import UUID
from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from app.api.deps import CurrentAdminUserDep, CurrentDeviceCabinetDep, DBSessionDep
from app.core.exceptions import NotFoundError
from app.models.shopping_session import ShoppingSession
from app.schemas.session_reset import HardDeleteSessionRequest, ResetAckRequest, ResetSessionRequest
from app.services.session_reset_service import SessionResetService
from app.services.session_lifecycle_service import SessionLifecycleService

router = APIRouter()
device_router = APIRouter()


@router.get("")
def list_sessions(db: DBSessionDep, _: CurrentAdminUserDep,
                  offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100)):
    service = SessionResetService(db)
    rows = db.scalars(select(ShoppingSession).order_by(ShoppingSession.created_at.desc()).offset(offset).limit(limit)).all()
    return {"items": [service.describe(row) for row in rows], "total": db.scalar(select(func.count()).select_from(ShoppingSession)),
            "offset": offset, "limit": limit}


@router.get("/{session_id}")
def get_session(session_id: UUID, db: DBSessionDep, _: CurrentAdminUserDep):
    row = db.get(ShoppingSession, session_id)
    if row is None:
        operation = SessionResetService(db).operation(session_id)
        if operation:
            return {"id": str(session_id), "reset": SessionResetService(db).response(operation), "deleted": True}
        raise HTTPException(404, "Shopping session not found.")
    return SessionResetService(db).describe(row)


@router.post("/{session_id}/reset", status_code=202)
def reset_session(session_id: UUID, payload: ResetSessionRequest, db: DBSessionDep, admin: CurrentAdminUserDep):
    try:
        result = SessionResetService(db).request(session_id, admin.id, payload)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    if result["hard_deleted_at"] is None:
        SessionLifecycleService(db).publish_from_thread(session_id)
    return JSONResponse(status_code=200 if result["state"] == "COMPLETED" else 202, content=jsonable_encoder(result))


@router.post("/{session_id}/hard-delete")
def hard_delete_session(session_id: UUID, payload: HardDeleteSessionRequest, db: DBSessionDep, admin: CurrentAdminUserDep):
    return SessionResetService(db).hard_delete(session_id, admin.id, payload)


@device_router.get("/reset-commands")
def reset_commands(db: DBSessionDep, cabinet: CurrentDeviceCabinetDep):
    if cabinet is None:
        raise HTTPException(401, "Cabinet-bound device authentication required.")
    return {"commands": SessionResetService(db).pending(cabinet.id)}


@device_router.post("/reset-commands/{operation_id}/ack")
def reset_ack(operation_id: UUID, payload: ResetAckRequest, db: DBSessionDep, cabinet: CurrentDeviceCabinetDep):
    if cabinet is None:
        raise HTTPException(401, "Cabinet-bound device authentication required.")
    try:
        result = SessionResetService(db).acknowledge(operation_id, cabinet.id, payload)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    SessionLifecycleService(db).publish_from_thread(payload.session_id)
    return result
