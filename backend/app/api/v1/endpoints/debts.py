from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import CurrentUserDep, DBSessionDep
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.schemas.debt import (
    DebtListResponse, DebtRepaymentListResponse, DebtRepaymentResponse,
    DebtResponse, DebtSummaryResponse,
)
from app.services.debt_query_service import DebtQueryService

router = APIRouter()


@router.get("/summary", response_model=DebtSummaryResponse)
def get_debt_summary(db: DBSessionDep, current_user: CurrentUserDep):
    return DebtQueryService(db).summary(current_user.id)


@router.get("/repayments", response_model=DebtRepaymentListResponse)
def list_my_debt_repayments(
    db: DBSessionDep, current_user: CurrentUserDep,
    offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100),
    debt_id: UUID | None = None,
):
    service = DebtQueryService(db)
    try:
        if debt_id is not None:
            service.get_debt(current_user.id, debt_id)
        rows, total = service.list_repayments(current_user.id, offset=offset, limit=limit, debt_id=debt_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DebtRepaymentListResponse(
        items=[service.repayment_response(allocation, topup_id) for allocation, topup_id in rows],
        total=total, limit=limit, offset=offset,
    )


@router.get("", response_model=DebtListResponse)
def list_my_debts(
    db: DBSessionDep, current_user: CurrentUserDep,
    offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100),
):
    service = DebtQueryService(db)
    try:
        debts, total = service.list_debts(current_user.id, offset=offset, limit=limit)
    except BusinessValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DebtListResponse(items=[service.debt_response(current_user.id, debt) for debt in debts],
                            total=total, limit=limit, offset=offset)


@router.get("/{debt_id}", response_model=DebtResponse)
def get_my_debt(debt_id: UUID, db: DBSessionDep, current_user: CurrentUserDep):
    service = DebtQueryService(db)
    try:
        debt = service.get_debt(current_user.id, debt_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return service.debt_response(current_user.id, debt)
