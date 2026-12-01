from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException

from app.api.deps import CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner
from app.api.v1.endpoints.payments import _raise_payos_error
from app.schemas.payos import PayosCancelRequest
from app.schemas.payos_topup import PayosTopupCreateRequest, PayosTopupResponse, PendingPayosTopupResponse
from app.services.payos_topup_service import PayosTopupService


router = APIRouter()


@router.post("/me/topups/payos", response_model=PayosTopupResponse, summary="Create a verified payOS wallet funding request")
def create_topup(payload: PayosTopupCreateRequest, db: DBSessionDep, user: CurrentUserDep,
        key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
    try:
        return PayosTopupService(db).create(user.id, amount=payload.amount, note=payload.description, key=key)
    except Exception as exc:
        _raise_payos_error(exc)


@router.get("/me/topups/payos/pending", response_model=PendingPayosTopupResponse)
def pending_topup(db: DBSessionDep, user: CurrentUserDep):
    return {"topup": PayosTopupService(db).pending(user.id)}


def owned(service, identity, user):
    try:
        topup = service.get(identity)
    except Exception as exc:
        _raise_payos_error(exc)
    ensure_owner(owner_id=topup.user_id, current_user=user, resource_name="payOS wallet top-ups")
    return topup


@router.get("/me/topups/payos/{topup_id}", response_model=PayosTopupResponse,
    summary="Refresh payOS funding status; only verified provider data can credit the wallet")
def refresh_topup(topup_id: UUID, db: DBSessionDep, user: CurrentUserDep):
    service = PayosTopupService(db)
    owned(service, topup_id, user)
    try:
        return service.refresh(topup_id)
    except Exception as exc:
        _raise_payos_error(exc)


@router.post("/me/topups/payos/{topup_id}/cancel", response_model=PayosTopupResponse)
def cancel_topup(topup_id: UUID, payload: PayosCancelRequest, db: DBSessionDep, user: CurrentUserDep):
    service = PayosTopupService(db)
    owned(service, topup_id, user)
    try:
        return service.cancel(topup_id, payload.cancellation_reason)
    except Exception as exc:
        _raise_payos_error(exc)
