from fastapi import APIRouter, HTTPException, Request, Query
from sqlalchemy import select, union_all, literal, func
from app.models.terms_acceptance import TermsAcceptance
from app.models.verified_terms import TermsConsentEvidence

from app.api.deps import CurrentUserDep, DBSessionDep
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError
from app.schemas.debt import (
    DebtTermsStatusResponse, TermsAcceptanceRequest,
    TermsAcceptanceResponse, TermsAcceptanceStatusResponse,
)
from app.services.terms_acceptance_service import TermsAcceptanceService
from app.services.terms_document_service import TermsDocumentService, TermsConsentError

router = APIRouter()


@router.get("/current", response_model=DebtTermsStatusResponse)
def get_current_terms(db: DBSessionDep):
    if settings.ACADEMIC_DEMO_MODE:
        from app.services.academic_demo_service import AcademicDemoService
        doc = AcademicDemoService(db).documents()['documents']['purchase']
        return DebtTermsStatusResponse(mode='demo', terms_version=doc['version'],
            document_sha256=doc['document_sha256'], document_url=None,
            acceptance_required_for_purchase=settings.DEBT_SETTLEMENT_ENABLED,
            debt_settlement_enabled=settings.DEBT_SETTLEMENT_ENABLED)
    registry = TermsDocumentService(db)
    document, generation = registry.snapshot()
    return DebtTermsStatusResponse(
        terms_version=document.terms_version if document else settings.PURCHASE_TERMS_VERSION,
        document_sha256=document.document_sha256 if document else None,
        document_url=document.document_url if document else None,
        acceptance_required_for_purchase=settings.DEBT_SETTLEMENT_ENABLED,
        debt_settlement_enabled=settings.DEBT_SETTLEMENT_ENABLED,
        generation=generation,
        approved_document={"id": str(document.id), "terms_version": document.terms_version,
            "document_url": document.document_url, "document_sha256": document.document_sha256,
            "content_encoding": document.content_encoding} if document else None,
    )


@router.get("/acceptance", response_model=TermsAcceptanceStatusResponse)
def get_my_terms_acceptance(db: DBSessionDep, current_user: CurrentUserDep):
    if settings.ACADEMIC_DEMO_MODE:
        return TermsAcceptanceStatusResponse(mode='demo',
            terms_version=TermsAcceptanceService(db).current_version(), accepted=False,
            demo_acknowledged=TermsAcceptanceService(db).is_current_accepted(current_user.id))
    acceptance = TermsAcceptanceService(db).get_current(current_user.id)
    return TermsAcceptanceStatusResponse(
        terms_version=acceptance.terms_version if acceptance else TermsAcceptanceService(db).current_version(),
        accepted=acceptance is not None,
        acceptance=TermsAcceptanceResponse.model_validate(acceptance, from_attributes=True) if acceptance else None,
    )


@router.post("/acceptance", response_model=TermsAcceptanceResponse)
def accept_current_terms(
    payload: TermsAcceptanceRequest, request: Request,
    db: DBSessionDep, current_user: CurrentUserDep,
):
    try:
        acceptance = TermsAcceptanceService(db).record(
            current_user.id, payload.terms_version, source="api",
            displayed_content_hash=payload.displayed_content_hash,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            request_id=request.headers.get("x-request-id"),
        )
    except TermsConsentError:
        db.rollback()
        raise
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return TermsAcceptanceResponse.model_validate(acceptance, from_attributes=True)


@router.get("/history")
def get_my_terms_history(db: DBSessionDep, current_user: CurrentUserDep,
                         offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    # Legacy entries remain visible with their original evidence, never inferred snapshots.
    verified = select(TermsConsentEvidence.id, TermsConsentEvidence.terms_version,
        TermsConsentEvidence.accepted_at, TermsConsentEvidence.document_url,
        TermsConsentEvidence.document_sha256, TermsConsentEvidence.acceptance_source,
        literal(True).label("verified")).where(TermsConsentEvidence.user_id == current_user.id)
    legacy = select(TermsAcceptance.id, TermsAcceptance.terms_version,
        TermsAcceptance.accepted_at, literal(None).label("document_url"),
        TermsAcceptance.document_sha256, TermsAcceptance.acceptance_source,
        literal(False).label("verified")).where(TermsAcceptance.user_id == current_user.id)
    history = union_all(verified, legacy).subquery()
    items = db.execute(select(history).order_by(history.c.accepted_at.desc(), history.c.id)
        .offset(offset).limit(limit)).mappings().all()
    return {"items": [dict(item) for item in items], "offset": offset, "limit": limit,
            "total": db.scalar(select(func.count()).select_from(history))}
