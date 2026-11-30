from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status

from app.api.deps import DBSessionDep
from app.core.exceptions import (
    BusinessValidationError,
    ConflictError,
    InvalidPayosWebhookError,
    NotFoundError,
    PayosGatewayError,
    PayosNotConfiguredError,
)
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.payment import PaymentRequest, PaymentResponse, RefundRequest, RefundResponse
from app.schemas.payos import (
    PayosCancelRequest,
    PayosConfirmWebhookRequest,
    PayosConfirmWebhookResponse,
    PayosPaymentResponse,
    PayosPaymentResult,
    PayosPaymentCreateRequest,
    PayosWebhookAck,
)
from app.services.payment_service import PaymentService
from app.services.payos_service import PayosService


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
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PaymentResponse:
    service = PaymentService(db)
    try:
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

    return PaymentResponse(
        message="Wallet payment completed successfully.",
        order=order,
        transaction=transaction,
        wallet_balance_after=wallet_balance_after,
    )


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
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RefundResponse:
    service = PaymentService(db)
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

    return RefundResponse(
        message="Order refund completed successfully.",
        order=order,
        transaction=transaction,
        wallet_balance_after=wallet_balance_after,
    )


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
) -> PayosPaymentResult:
    service = PayosService(db)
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
def get_payos_payment(order_id: UUID, db: DBSessionDep) -> PayosPaymentResponse:
    service = PayosService(db)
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
) -> PayosPaymentResult:
    service = PayosService(db)
    try:
        payment = service.cancel_payment_link(order_id, payload.cancellation_reason)
    except Exception as exc:
        _raise_payos_error(exc)
    return PayosPaymentResult(message="PayOS payment link cancelled.", payment=PayosPaymentResponse.model_validate(payment))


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
        service.handle_webhook(payload)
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
def confirm_payos_webhook(payload: PayosConfirmWebhookRequest, db: DBSessionDep) -> PayosConfirmWebhookResponse:
    service = PayosService(db)
    try:
        result = service.confirm_webhook(payload.webhook_url)
    except Exception as exc:
        _raise_payos_error(exc)
    return PayosConfirmWebhookResponse.model_validate(result)
