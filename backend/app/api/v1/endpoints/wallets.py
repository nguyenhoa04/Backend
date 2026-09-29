from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.deps import DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.wallet import (
    WalletCreateRequest,
    WalletResponse,
    WalletTransactionListResponse,
    WalletTopUpRequest,
    WalletTopUpResponse,
)
from app.services.wallet_service import WalletService


router = APIRouter()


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
def create_wallet(user_id: UUID, payload: WalletCreateRequest, db: DBSessionDep) -> WalletResponse:
    return WalletService(db).create_wallet(user_id=user_id, currency=payload.currency)


@router.get(
    "/users/{user_id}",
    response_model=WalletResponse,
    summary="Get wallet by user ID",
    description="Retrieve the wallet associated with a specific user.",
    responses={404: {"model": ErrorEnvelopeResponse}},
)
def get_wallet_by_user(user_id: UUID, db: DBSessionDep) -> WalletResponse:
    return WalletService(db).get_wallet_by_user_id(user_id)


@router.post(
    "/users/{user_id}/topup",
    response_model=WalletTopUpResponse,
    summary="Top up wallet",
    description="Perform a mock wallet top-up and create a wallet transaction ledger record.",
    responses={
        400: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
        422: {"model": ErrorEnvelopeResponse},
    },
)
def topup_wallet(user_id: UUID, payload: WalletTopUpRequest, db: DBSessionDep) -> WalletTopUpResponse:
    wallet, transaction = WalletService(db).topup_wallet(user_id, payload.amount, payload.description)
    return WalletTopUpResponse(wallet=wallet, transaction=transaction)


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
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> WalletTransactionListResponse:
    items, total = WalletService(db).get_wallet_transactions(wallet_id, offset=offset, limit=limit)
    return WalletTransactionListResponse(items=items, total=total, limit=limit, offset=offset)
