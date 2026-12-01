from uuid import UUID

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from app.api.deps import CurrentAdminUserDep, CurrentUserDep, DBSessionDep
from app.api.authorization import ensure_owner_or_admin, ensure_owner_or_staff
from app.api.idempotency import begin_idempotent_request, complete_idempotent_request, recoverable_idempotency_record
from app.core.exceptions import BusinessValidationError, ConflictError, NotFoundError
from app.models.idempotency_key import IdempotencyKey, IdempotencyKeyStatus
from app.models.wallet_transaction import WalletTransactionDirection, WalletTransactionStatus, WalletTransactionType
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.wallet import (
    WalletCreateRequest,
    WalletReconciliationResult,
    WalletResponse,
    WalletTransactionListResponse,
    WalletTopUpRequest,
    WalletTopUpResponse,
)
from app.services.wallet_service import WalletService
from app.services.transaction_lock import lock_row
from app.core.config import settings


router = APIRouter()


def _ensure_wallet_read_scope(user_id: UUID, current_user: CurrentUserDep) -> None:
    ensure_owner_or_staff(
        owner_id=user_id,
        current_user=current_user,
        resource_name="wallet",
    )


def _ensure_wallet_mutation_scope(user_id: UUID, current_user: CurrentUserDep) -> None:
    ensure_owner_or_admin(
        owner_id=user_id,
        current_user=current_user,
        resource_name="wallet",
    )


@router.post(
    "/users/{user_id}",
    response_model=WalletResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create wallet for user",
    description="Create one internal wallet for a user. A user can only have one wallet.",
    responses={
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def create_wallet(
    user_id: UUID,
    payload: WalletCreateRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
) -> WalletResponse:
    _ensure_wallet_mutation_scope(user_id, current_user)
    service = WalletService(db)
    try:
        return service.create_wallet(user_id=user_id, currency=payload.currency)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/users/{user_id}",
    response_model=WalletResponse,
    summary="Get wallet by user ID",
    description="Retrieve the wallet associated with a specific user.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_wallet_by_user(user_id: UUID, db: DBSessionDep, current_user: CurrentUserDep) -> WalletResponse:
    _ensure_wallet_read_scope(user_id, current_user)
    service = WalletService(db)
    try:
        return service.get_wallet_by_user_id(user_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/users/{user_id}/topup",
    response_model=WalletTopUpResponse,
    summary="Top up wallet",
    description="Perform a mock wallet top-up and create a wallet transaction ledger record.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        409: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def topup_wallet(
    user_id: UUID,
    payload: WalletTopUpRequest,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> WalletTopUpResponse:
    _ensure_wallet_mutation_scope(user_id, current_user)
    if not settings.MOCK_WALLET_TOPUP_ENABLED or (settings.PAYOS_ENABLED and not settings.PAYOS_SANDBOX):
        raise HTTPException(status_code=403, detail="Mock wallet top-ups are disabled. Use payOS wallet funding.")
    if idempotency_key and idempotency_key.startswith("payos-topup:"):
        raise HTTPException(status_code=400, detail="This idempotency namespace is reserved for verified payOS funding.")
    service = WalletService(db)
    # Recover the old commit-before-response gap only with matching request
    # identity and a separately proven, committed credit. Never allocate again.
    idempotency_record = recoverable_idempotency_record(
        db, key=idempotency_key, method=request.method, path=request.url.path, body=payload,
    )
    if idempotency_record:
        durable = service.wallet_transaction_repository.get_by_idempotency_key(idempotency_key)
        if not (durable and durable.user_id == user_id and durable.amount == payload.amount
                and durable.transaction_type == WalletTransactionType.TOPUP
                and durable.direction == WalletTransactionDirection.CREDIT
                and durable.status == WalletTransactionStatus.COMPLETED):
            idempotency_record = None
        else:
            idempotency_record = lock_row(db, IdempotencyKey, idempotency_record.id)
            if idempotency_record.status == IdempotencyKeyStatus.COMPLETED:
                return JSONResponse(status_code=idempotency_record.response_status_code or 200,
                                    content=idempotency_record.response_body)
    if idempotency_record is None:
        idempotency_record = begin_idempotent_request(
            db, key=idempotency_key, method=request.method, path=request.url.path, body=payload,
        )
    if isinstance(idempotency_record, JSONResponse):
        return idempotency_record
    try:
        wallet, transaction = service.topup_wallet(
            user_id,
            payload.amount,
            payload.description,
            idempotency_key=idempotency_key,
            commit=False,
        )
        response = WalletTopUpResponse(wallet=wallet, transaction=transaction)
        completed = complete_idempotent_request(
            db, idempotency_record, response_body=response, status_code=status.HTTP_200_OK,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ConflictError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise
    service.publish_balance(user_id)
    service.publish_settlements(transaction)
    return completed


@router.get(
    "/admin/reconciliation",
    response_model=WalletReconciliationResult,
    summary="Reconcile wallet ledger balances",
    description="Read-only admin check comparing each wallet cached balance to the latest wallet ledger balance_after.",
    responses={403: {"model": ErrorEnvelopeResponse}},
)
def reconcile_wallets(
    db: DBSessionDep,
    _: CurrentAdminUserDep,
) -> WalletReconciliationResult:
    return WalletService(db).reconcile_all_wallets()


@router.get(
    "/{wallet_id}/transactions",
    response_model=WalletTransactionListResponse,
    summary="List wallet transactions",
    description="Retrieve wallet transaction history for a specific wallet.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def list_wallet_transactions(
    wallet_id: UUID,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> WalletTransactionListResponse:
    service = WalletService(db)
    try:
        wallet = service.wallet_repository.get_by_id(wallet_id)
        if wallet is None:
            raise NotFoundError("Wallet not found.")
        _ensure_wallet_read_scope(wallet.user_id, current_user)
        items, total = service.get_wallet_transactions(
            wallet_id,
            offset=offset,
            limit=limit,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except BusinessValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return WalletTransactionListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )
