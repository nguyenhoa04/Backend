from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class DebtRepaymentResponse(BaseModel):
    id: UUID
    debt_id: UUID
    wallet_transaction_id: UUID
    topup_id: UUID | None = None
    amount: int
    repaid_at: datetime


class DebtResponse(BaseModel):
    id: UUID
    user_id: UUID
    order_id: UUID
    session_id: UUID | None
    original_amount: int
    remaining_amount: int
    currency: str
    status: str
    due_at: datetime | None
    write_off_at: datetime | None
    written_off_at: datetime | None
    created_at: datetime
    updated_at: datetime
    repayments: list[DebtRepaymentResponse]


class DebtListResponse(BaseModel):
    items: list[DebtResponse]
    total: int
    limit: int
    offset: int


class DebtRepaymentListResponse(BaseModel):
    items: list[DebtRepaymentResponse]
    total: int
    limit: int
    offset: int


class DebtSummaryResponse(BaseModel):
    outstanding_debt_total: int
    wallet_balance: int | None
    minimum_balance: int
    required_topup: int
    purchase_eligible: bool
    eligibility_reasons: list[str]
    debt_settlement_enabled: bool
    terms_version: str
    terms_acceptance_required: bool
    terms_accepted: bool
    blockers: list[str] = []
    primary_reason: str | None = None
    terms_required: bool = False


class DebtTermsStatusResponse(BaseModel):
    mode: str = "official"
    terms_version: str
    document_sha256: str | None
    document_url: str | None
    acceptance_required_for_purchase: bool
    debt_settlement_enabled: bool
    approved_document: dict | None = None
    generation: int = 0


class TermsAcceptanceRequest(BaseModel):
    terms_version: str = Field(min_length=1, max_length=64)
    displayed_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class TermsAcceptanceResponse(BaseModel):
    id: UUID
    user_id: UUID
    terms_version: str
    accepted_at: datetime
    acceptance_source: str
    document_sha256: str | None
    document_url: str
    document_id: UUID
    displayed_content_hash: str



class TermsAcceptanceStatusResponse(BaseModel):
    mode: str = "official"
    demo_acknowledged: bool = False
    terms_version: str
    accepted: bool
    acceptance: TermsAcceptanceResponse | None = None
