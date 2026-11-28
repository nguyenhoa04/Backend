from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select, inspect
from app.api.deps import CurrentUserDep, DBSessionDep
from app.core.config import settings
from app.models.account_consent import AccountConsentEvent
from app.services.account_consent_service import AccountConsentService
from app.services.terms_document_service import TermsConsentError
from app.services.registration_preview import draft_preview

router = APIRouter()

@router.get('/registration')
def registration_documents(db: DBSessionDep):
    if settings.ACADEMIC_DEMO_MODE:
        from app.services.academic_demo_service import AcademicDemoService
        return AcademicDemoService(db).documents()
    service = AccountConsentService(db)
    policy = service.effective_policy()
    if policy is not None:
        documents = service.documents(policy)
        result = {}
        for purpose, doc in documents.items():
            try:
                service.verify(doc)
            except TermsConsentError:
                if purpose != 'research':
                    raise
                # Invalid optional material is neither displayed nor accepted.
                # Mandatory account registration must remain available without it.
                continue
            result[purpose] = {'status': doc.status, 'version': doc.version,
                               'document_url': doc.document_url, 'document_sha256': doc.document_sha256,
                               'content': doc.content_bytes.decode('utf-8')}
            if purpose == 'terms' and doc.summary_bytes:
                result['summary'] = {'status': doc.status, 'version': doc.version, 'document_sha256': doc.summary_sha256,
                                     'content': doc.summary_bytes.decode('utf-8')}
        return {'mode': 'active', 'generation': policy.generation, 'documents': result,
                'registration_required': True}
    if settings.REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED:
        try:
            return draft_preview()
        except (ValueError, OSError, KeyError) as exc:
            raise HTTPException(503, 'Draft content integrity check failed.') from exc
    return {'mode': 'off', 'generation': 0, 'documents': {}, 'registration_required': False}

@router.get('/history')
def consent_history(db: DBSessionDep, current_user: CurrentUserDep,
                    offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    if not inspect(db.get_bind()).has_table('account_consent_events'):
        return {'items': [], 'offset': offset, 'limit': limit}
    rows = db.scalars(select(AccountConsentEvent).where(AccountConsentEvent.user_id == current_user.id)
                      .order_by(AccountConsentEvent.sequence.desc()).offset(offset).limit(limit)).all()
    return {'items': [{'sequence': row.sequence, 'purpose': row.purpose, 'version': row.version,
                      'document_sha256': row.document_sha256, 'action': row.action,
                      'recorded_at': row.recorded_at} for row in rows], 'offset': offset, 'limit': limit}

@router.post('/research/withdraw')
def withdraw_research(db: DBSessionDep, current_user: CurrentUserDep):
    # Withdrawal remains available even when new registration consent is disabled.
    if not inspect(db.get_bind()).has_table('account_consent_events'):
        return {'research_consent': False}
    return AccountConsentService(db).withdraw_research(current_user.id)
