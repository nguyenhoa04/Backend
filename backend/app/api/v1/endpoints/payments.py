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
from app.core.exceptions import (BusinessValidationError, ConflictError, NotFoundError,
    InvalidPayosWebhookError, PayosGatewayError, PayosNotConfiguredError)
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
from app.schemas.payos import (PayosCancelRequest, PayosConfirmWebhookRequest,
    PayosConfirmWebhookResponse, PayosPaymentResponse, PayosPaymentResult,
    PayosPaymentCreateRequest, PayosWebhookAck)
from app.services.payos_service import PayosService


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


def _raise_payos_error(exc: Exception) -> None:
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, BusinessValidationError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, PayosNotConfiguredError):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    if isinstance(exc, PayosGatewayError):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    if isinstance(exc, InvalidPayosWebhookError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.post(
    "/orders/{order_id}/payos",
    response_model=PayosPaymentResult,
    summary="Create a payOS payment link",
    description=(
        "Create a payOS payment link for an unpaid order. "
        "The signature is generated with the checksum key. "
        "An open link is returned again instead of creating a second order code."
    ),
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        502: {"model": ErrorEnvelopeResponse},
        503: {"model": ErrorEnvelopeResponse},
    },
)
def create_payos_payment(
    order_id: UUID,
    payload: PayosPaymentCreateRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> PayosPaymentResult:
    service = PayosService(db)
    _authorize_payos_order(service, order_id, current_user)
    try:
        payment, created = service.create_payment_link(
            order_id,
            description=payload.description,
            return_url=payload.return_url,
            cancel_url=payload.cancel_url,
        )
    except Exception as exc:
        _raise_payos_error(exc)
    message = "PayOS payment link created." if created else "Existing payOS payment link returned."
    return PayosPaymentResult(message=message, payment=PayosPaymentResponse.model_validate(payment))


@router.get(
    "/orders/{order_id}/payos",
    response_model=PayosPaymentResponse,
    summary="Get payOS payment link",
    description="Refresh the latest payOS payment link for an order and settle the order when payOS reports it as paid.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        502: {"model": ErrorEnvelopeResponse},
        503: {"model": ErrorEnvelopeResponse},
    },
)
def get_payos_payment(order_id: UUID, db: DBSessionDep, current_user: CurrentUserDep) -> PayosPaymentResponse:
    service = PayosService(db)
    _authorize_payos_order(service, order_id, current_user, allow_admin=True)
    try:
        payment = service.get_payment_link(order_id)
    except Exception as exc:
        _raise_payos_error(exc)
    return payment


@router.post(
    "/orders/{order_id}/payos/cancel",
    response_model=PayosPaymentResult,
    summary="Cancel a payOS payment link",
    description="Cancel an open payOS payment link. Paid links cannot be cancelled here.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        502: {"model": ErrorEnvelopeResponse},
        503: {"model": ErrorEnvelopeResponse},
    },
)
def cancel_payos_payment(
    order_id: UUID,
    payload: PayosCancelRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> PayosPaymentResult:
    service = PayosService(db)
    _authorize_payos_order(service, order_id, current_user)
    try:
        payment = service.cancel_payment_link(order_id, payload.cancellation_reason)
    except Exception as exc:
        _raise_payos_error(exc)
    message = ("PayOS payment link cancelled." if payment.status.value == "CANCELLED"
               else "PayOS payment status refreshed; cancellation was not confirmed.")
    return PayosPaymentResult(message=message, payment=PayosPaymentResponse.model_validate(payment))


@router.post(
    "/payos/webhook",
    response_model=PayosWebhookAck,
    summary="Receive a payOS payment webhook",
    description=(
        "payOS sends payment data to this endpoint. "
        "The body signature is verified with the checksum key before an order is marked paid. "
        "Unknown order codes still return success so webhook URL confirmation can complete."
    ),
    responses={400: {"model": ErrorEnvelopeResponse}, 503: {"model": ErrorEnvelopeResponse}},
)
async def receive_payos_webhook(request: Request, db: DBSessionDep) -> PayosWebhookAck:
    payload = await request.body()
    service = PayosService(db)
    try:
        # Financial work is synchronous, as are the other payment endpoints.
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(service.handle_webhook, payload)
    except Exception as exc:
        _raise_payos_error(exc)
    return PayosWebhookAck(success=True)


@router.post(
    "/payos/webhook/confirm",
    response_model=PayosConfirmWebhookResponse,
    summary="Confirm a payOS webhook URL",
    description=(
        "Ask payOS to validate and save the webhook URL for this payment channel. "
        "payOS sends a sample webhook to that URL during confirmation."
    ),
    responses={
        400: {"model": ErrorEnvelopeResponse},
        502: {"model": ErrorEnvelopeResponse},
        503: {"model": ErrorEnvelopeResponse},
    },
)
def confirm_payos_webhook(payload: PayosConfirmWebhookRequest, db: DBSessionDep,
                          _: CurrentAdminUserDep) -> PayosConfirmWebhookResponse:
    service = PayosService(db)
    try:
        result = service.confirm_webhook(payload.webhook_url)
    except Exception as exc:
        _raise_payos_error(exc)
    return PayosConfirmWebhookResponse.model_validate(result)


def _authorize_payos_order(service, order_id, user, *, allow_admin=False):
    order = service.order_repository.get_by_id(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    check = ensure_owner_or_admin if allow_admin else ensure_owner
    check(owner_id=order.user_id, current_user=user, resource_name="payOS payments")
