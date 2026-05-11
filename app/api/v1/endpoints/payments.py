from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentUserDep, DBSessionDep
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.user import UserRole
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.payment import PaymentRequest, PaymentResponse, RefundRequest, RefundResponse
from app.services.payment_service import PaymentService


router = APIRouter()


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
        order_to_pay = service.order_repository.get_by_id(order_id)
        if order_to_pay is None:
            raise NotFoundError("Order not found.")
        if current_user.id != order_to_pay.user_id and current_user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only pay your own orders.")
        order, transaction, wallet_balance_after = service.complete_wallet_payment(
            order_id=order_id,
            description=payload.description,
            idempotency_key=idempotency_key,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    response = PaymentResponse(
        message="Wallet payment completed successfully.",
        order=order,
        transaction=transaction,
        wallet_balance_after=wallet_balance_after,
    )
    return complete_idempotent_request(db, idempotency_record, response_body=response, status_code=status.HTTP_200_OK)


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
    current_user: CurrentUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RefundResponse:
    service = PaymentService(db)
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
        order_to_refund = service.order_repository.get_by_id(order_id)
        if order_to_refund is None:
            raise NotFoundError("Order not found.")
        if current_user.id != order_to_refund.user_id and current_user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only refund your own orders.")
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
