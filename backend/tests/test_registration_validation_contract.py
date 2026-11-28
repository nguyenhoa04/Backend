"""Registration protocol regressions; all users/approvals exist in test fixtures only."""
import pytest
from sqlalchemy import select, func
from app.core.config import settings
from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.models.account_consent import AccountConsentEvent
from app.models.verified_terms import TermsConsentEvidence
from test_account_consent import active_policy, registration
from terms_fixtures import publish_test_terms, TEST_CONTENT, TEST_HASH


@pytest.mark.parametrize('field,value,kind', [
    ('email', 'demo@', 'value_error'),
    ('full_name', 'A', 'string_too_short'),
    ('full_name', 'A'*256, 'string_too_long'),
    ('password', 'A'*129, 'string_too_long'),
    ('password', '😀'*4, 'string_too_short'),
    ('phone_number', '1'*21, 'string_too_long'),
])
def test_invalid_registration_reports_exact_field_and_creates_nothing(client, db_session, field, value, kind):
    payload = registration()
    payload[field] = value
    response = client.post('/api/v1/auth/register', json=payload)
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'validation_error'
    rows = response.json()['error']['details']
    assert any(row['loc']==['body',field] and row['type']==kind for row in rows)
    for model in (User, RefreshToken, AccountConsentEvent, TermsConsentEvidence):
        assert db_session.scalar(select(func.count()).select_from(model)) == 0


def test_preview_valid_registration_and_login_without_fake_legal_acceptance(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', False)
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', False)
    metadata = client.get('/api/v1/account-terms/registration').json()
    assert metadata['mode']=='draft' and metadata['generation']==0
    purchase = client.get('/api/v1/terms/current').json()
    assert purchase['approved_document'] is None
    assert purchase['acceptance_required_for_purchase'] is False
    payload = registration()
    created = client.post('/api/v1/auth/register', json=payload)
    assert created.status_code == 201, created.text
    logged_in = client.post('/api/v1/auth/login', json={'email':payload['email'],'password':payload['password']})
    assert logged_in.status_code == 200
    me = client.get('/api/v1/auth/me',headers={'Authorization':'Bearer '+logged_in.json()['access_token']})
    assert me.status_code == 200 and me.json()['user']['id']==created.json()['user']['id']
    assert client.post('/api/v1/auth/login',json={'email':payload['email'],'password':'WrongPass123'}).status_code==401
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent))==0
    assert db_session.scalar(select(func.count()).select_from(TermsConsentEvidence))==0


def test_corrected_active_signup_records_independent_proofs_and_can_login(client, db_session, active_policy, monkeypatch):
    purchase = publish_test_terms(db_session)
    monkeypatch.setattr('app.services.terms_document_service.fetch_document',lambda _:TEST_CONTENT)
    payload = registration(active_policy, research=False)
    payload.update(terms_version=purchase.terms_version,displayed_content_hash=TEST_HASH)
    invalid = dict(payload,full_name='A')
    assert client.post('/api/v1/auth/register',json=invalid).status_code==422
    assert db_session.scalar(select(func.count()).select_from(User))==0
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent))==0
    created = client.post('/api/v1/auth/register',json=payload)
    assert created.status_code==201,created.text
    assert {(e.purpose,e.action) for e in db_session.scalars(select(AccountConsentEvent))}=={('terms','accepted'),('privacy','acknowledged')}
    assert db_session.scalar(select(func.count()).select_from(TermsConsentEvidence))==1
    assert client.post('/api/v1/auth/login',json={'email':payload['email'],'password':payload['password']}).status_code==200
