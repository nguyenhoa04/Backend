from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentAdminUserDep, CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner, ensure_owner_or_admin
from app.api.idempotency import (
    begin_idempotent_request,
    complete_idempotent_error,
    complete_idempotent_request,
    recoverable_idempotency_record,
)
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.payment import (
    PaymentAttemptListResponse,
    PaymentRequest,
    LegacyDebtRepairRequest,
    PaymentResponse,
    RefundRequest,
    RefundResponse,
)
from app.services.payment_service import PaymentService
from app.services.session_lifecycle_service import SessionLifecycleService


router = APIRouter()


@router.post("/orders/{order_id}/repair-for-settlement", summary="Audit and repair a closed legacy debt session")
def repair_legacy_debt(order_id: UUID, payload: LegacyDebtRepairRequest, db: DBSessionDep,
                       current_user: CurrentAdminUserDep, request: Request,
                       idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    record = begin_idempotent_request(db, key=idempotency_key, method=request.method,
        path=request.url.path, body=payload)
    if isinstance(record, JSONResponse):
        return record
    try:
        response = PaymentService(db).repair_legacy_debt_for_settlement(order_id,
            reason=payload.reason, actor_id=current_user.id)
    except (NotFoundError, ConflictError, BusinessValidationError) as exc:
        db.rollback()
        raise HTTPException(status_code=404 if isinstance(exc, NotFoundError) else 409, detail=str(exc)) from exc
    # The existing idempotency record is the durable administrative audit trail.
    return complete_idempotent_request(db, record, response_body=response, status_code=200)


@router.post(
    "/orders/{order_id}/pay",
    response_model=PaymentResponse,
    summary="Pay order with wallet",
    description="Debit the user's internal wallet, create a wallet transaction, update the order payment status, and complete the shopping session on success.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def complete_order_payment(
    order_id: UUID,
    payload: PaymentRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    service = PaymentService(db)
    order_to_pay = service.order_repository.get_by_id(order_id)
    if order_to_pay is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    ensure_owner(
        owner_id=order_to_pay.user_id,
        current_user=current_user,
        resource_name="order payments",
    )
    recovery = recoverable_idempotency_record(db, key=idempotency_key, method=request.method,
                                             path=request.url.path, body=payload)
    attempt = service.payment_attempt_repository.get_by_idempotency_key(idempotency_key) if recovery else None
    transaction = service.wallet_transaction_repository.get_by_idempotency_key(idempotency_key) if recovery else None
    idempotency_record = recovery if (recovery and (
        (attempt and attempt.order_id == order_id) or (transaction and transaction.order_id == order_id)
    )) else begin_idempotent_request(
        db,
        key=idempotency_key,
        method=request.method,
        path=request.url.path,
        body=payload,
    )
    if isinstance(idempotency_record, JSONResponse):
        return idempotency_record
    lifecycle = SessionLifecycleService(db)
    if order_to_pay.session_id and order_to_pay.payment_status.value != "paid":
        lifecycle.publish_from_thread(order_to_pay.session_id, "payment_processing")
    try:
        order, transaction, wallet_balance_after = service.complete_wallet_payment(
            order_id=order_id,
            description=payload.description,
            idempotency_key=idempotency_key,
        )
    except NotFoundError as exc:
        if order_to_pay.session_id:
            lifecycle.publish_from_thread(order_to_pay.session_id)
        return complete_idempotent_error(
            db, idempotency_record, detail=str(exc), status_code=status.HTTP_404_NOT_FOUND
        )
    except ConflictError as exc:
        if order_to_pay.session_id:
            lifecycle.publish_from_thread(order_to_pay.session_id)
        return complete_idempotent_error(
            db, idempotency_record, detail=str(exc), status_code=status.HTTP_409_CONFLICT
        )
    except BusinessValidationError as exc:
        if order_to_pay.session_id:
            lifecycle.publish_from_thread(order_to_pay.session_id)
        return complete_idempotent_error(
            db, idempotency_record, detail=str(exc), status_code=status.HTTP_400_BAD_REQUEST
        )

    response = PaymentResponse(
        message="Wallet payment completed successfully.",
        order=order,
        transaction=transaction,
        wallet_balance_after=wallet_balance_after,
    )
    if order.session_id:
        lifecycle.publish_from_thread(order.session_id)
    return complete_idempotent_request(db, idempotency_record, response_body=response, status_code=status.HTTP_200_OK)


@router.get(
    "/orders/{order_id}/attempts",
    response_model=PaymentAttemptListResponse,
    summary="List payment attempts for an order",
)
def list_order_payment_attempts(
    order_id: UUID,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> PaymentAttemptListResponse:
    service = PaymentService(db)
    try:
        order, attempts = service.list_payment_attempts(order_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    ensure_owner_or_admin(
        owner_id=order.user_id,
        current_user=current_user,
        resource_name="order payment attempts",
    )
    return PaymentAttemptListResponse(items=attempts, total=len(attempts))


@router.post(
    "/orders/{order_id}/refund",
    response_model=RefundResponse,
    summary="Refund order payment",
    description="Refund a paid order back to the user's internal wallet and create a refund wallet transaction.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def refund_order_payment(
    order_id: UUID,
    payload: RefundRequest,
    db: DBSessionDep,
    _: CurrentAdminUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RefundResponse:
    service = PaymentService(db)
    order_to_refund = service.order_repository.get_by_id(order_id)
    if order_to_refund is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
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
        order, transaction, wallet_balance_after = service.refund_order_payment(
            order_id=order_id,
            reason=payload.reason,
            idempotency_key=idempotency_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    response = RefundResponse(
        message="Order refund completed successfully.",
        order=order,
        transaction=transaction,
        wallet_balance_after=wallet_balance_after,
    )
    return complete_idempotent_request(db, idempotency_record, response_body=response, status_code=status.HTTP_200_OK)
