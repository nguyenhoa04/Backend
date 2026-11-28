"""Owner-scoped demo history. These endpoints never write legal consent."""
from sqlalchemy import select
from app.api.deps import CurrentUserDep, DBSessionDep
from fastapi import APIRouter
from app.models.academic_demo import AcademicDemoAcknowledgement
from app.schemas.academic_demo import DemoAcknowledgements
from app.services.academic_demo_service import AcademicDemoService, validate_runtime, fail

router = APIRouter()


@router.get('/acknowledgements')
def history(db: DBSessionDep, user: CurrentUserDep):
    if validate_runtime(db) is None:
        fail()
    rows = db.scalars(select(AcademicDemoAcknowledgement).where(
        AcademicDemoAcknowledgement.user_id == user.id).order_by(AcademicDemoAcknowledgement.sequence)).all()
    return {'legal_consent': False, 'items': [{'purpose': r.purpose, 'version': r.version,
        'document_sha256': r.document_sha256, 'action': r.action, 'recorded_at': r.recorded_at} for r in rows]}


@router.post('/acknowledgements')
def acknowledge(payload: DemoAcknowledgements, db: DBSessionDep, user: CurrentUserDep):
    service = AcademicDemoService(db)
    prepared = service.prepare(payload)
    service.record(user.id, prepared)
    db.commit()
    return {'legal_consent': False, 'demo_acknowledged': True}


@router.post('/research/withdraw')
def withdraw_research(db: DBSessionDep, user: CurrentUserDep):
    AcademicDemoService(db).withdraw_research_preference(user.id)
    db.commit()
    return {'legal_consent': False, 'research_demo_preference': False}
