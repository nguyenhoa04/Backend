"""TEST FIXTURES ONLY: no runtime legal approval or production database access."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
from uuid import uuid4

import pytest
from sqlalchemy import select, func, text, update, delete
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.models.account_consent import AccountConsentEvent, AccountDocument, AccountPolicy
from app.models.user import User
from app.models.refresh_token import RefreshToken
from app.models.verified_terms import TermsConsentEvidence
from app.services.account_consent_service import AccountConsentService, is_draft_labelled
from app.services.terms_document_service import TermsConsentError
from app.schemas.user import UserCreateRequest
from app.services.user_service import UserService
from app.services.auth_service import AuthService

@pytest.fixture
def active_policy(db_session, monkeypatch):
    service = AccountConsentService(db_session)
    bodies = {}
    docs = {}
    for purpose in ('terms', 'privacy', 'research'):
        body = f'TEST FIXTURE ONLY — {purpose}\n'.encode()
        url = f'https://account.invalid/test/{purpose}'
        bodies[url] = body
        docs[purpose] = service.create_draft(purpose=purpose, version='TEST-v1', body=body,
            document_url=url, summary=b'TEST SUMMARY ONLY\n' if purpose == 'terms' else None)
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', bodies.__getitem__)
    service.activate(document_ids={k: d.id for k, d in docs.items()}, expected_generation=0,
        approver_identity='TEST ONLY', approval_reference='TEST ONLY',
        approval_timestamp=datetime.now(timezone.utc))
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', True)
    return docs


def registration(docs=None, research=False):
    payload = {'email': f'{uuid4().hex}@example.com', 'full_name': 'TEST USER', 'password': 'StrongPass123'}
    if docs:
        decisions = {p: {'version': d.version, 'document_sha256': d.document_sha256, 'confirmed': True}
                     for p, d in docs.items() if p != 'research' or research}
        payload['account_consents'] = {'generation': 1, **decisions}
    return payload


def test_local_drafts_are_pinned_and_summary_length():
    root = Path(__file__).resolve().parents[2] / 'docs/legal'
    for filename, digest in json.loads((root / 'draft-manifest.json').read_text()).items():
        body = (root / filename).read_bytes()
        assert hashlib.sha256(body).hexdigest() == digest
        assert is_draft_labelled(body)
    summary = (root / 'terms-registration-summary-v1.1-draft.md').read_text()
    assert 300 <= len(summary.split()) <= 400
    assert settings.DEBT_SETTLEMENT_ENABLED is False
    assert settings.DEBT_PROCESSING_JOB_ENABLED is False


def test_default_off_and_preview_never_record_consent(client, db_session, monkeypatch):
    assert settings.REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED is False
    assert client.get('/api/v1/account-terms/registration').json()['mode'] == 'off'
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    preview = client.get('/api/v1/account-terms/registration').json()
    assert preview['mode'] == 'draft' and preview['label'] == 'DRAFT — NOT EFFECTIVE'
    assert preview['registration_required'] is False
    privacy = preview['documents']['privacy']
    assert privacy['version'] == '1.0-draft' and privacy['status'] == 'DRAFT'
    assert privacy['document_sha256'] == PRIVACY_SHA256
    assert privacy['content'].encode() == (LEGAL_DIR / PRIVACY_FILE).read_bytes()
    assert db_session.scalar(select(func.count()).select_from(AccountDocument)) == 0
    assert client.post('/api/v1/auth/register', json=registration()).status_code == 201
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0
    # A malicious client cannot turn a preview click into evidence.
    payload = registration()
    payload['account_consents'] = {'generation': 1, **{p: {
        'version': preview['documents'][p]['version'],
        'document_sha256': preview['documents'][p]['document_sha256'], 'confirmed': True}
        for p in ('terms', 'privacy')}}
    assert client.post('/api/v1/auth/register', json=payload).status_code == 409
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0


def test_preview_integrity_failure(client, monkeypatch, tmp_path):
    import app.services.registration_preview as preview
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    monkeypatch.setattr(preview, 'LEGAL_DIR', tmp_path)
    (tmp_path / 'draft-manifest.json').write_text('{"terms-of-use-v1.1-draft.md":"' + '0'*64 + '"}')
    (tmp_path / 'terms-of-use-v1.1-draft.md').write_text('DRAFT tampered')
    assert client.get('/api/v1/account-terms/registration').status_code == 503

@pytest.mark.parametrize('path', ['/api/v1/auth/register', '/api/v1/users'])
@pytest.mark.parametrize('attack', ['omitted', 'unchecked', 'wrong_hash', 'stale_version', 'privacy_hash', 'privacy_version', 'privacy_missing', 'stale_generation', 'legacy_purchase'])
def test_all_public_registration_routes_require_current_account_evidence(client, db_session, active_policy, path, attack):
    payload = registration(active_policy)
    if attack == 'omitted': payload.pop('account_consents')
    elif attack == 'unchecked': payload['account_consents']['privacy']['confirmed'] = False
    elif attack == 'wrong_hash': payload['account_consents']['terms']['document_sha256'] = '0'*64
    elif attack == 'stale_version': payload['account_consents']['terms']['version'] = 'old'
    elif attack == 'privacy_hash': payload['account_consents']['privacy']['document_sha256'] = '0'*64
    elif attack == 'privacy_version': payload['account_consents']['privacy']['version'] = 'old'
    elif attack == 'privacy_missing': payload['account_consents'].pop('privacy')
    elif attack == 'stale_generation': payload['account_consents']['generation'] = 2
    else:
        payload.pop('account_consents')
        payload.update(terms_version='purchase-v1', displayed_content_hash='0'*64)
    assert client.post(path, json=payload).status_code == (422 if attack == 'privacy_missing' else 409)
    assert db_session.scalar(select(func.count()).select_from(User)) == 0
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0
    assert db_session.scalar(select(func.count()).select_from(RefreshToken)) == 0

@pytest.mark.parametrize('research', [False, True])
def test_registration_records_separate_atomic_decisions(client, db_session, active_policy, research):
    payload = registration(active_policy, research)
    if not research:
        payload['account_consents']['research'] = {'version': 'irrelevant', 'document_sha256': '0'*64, 'confirmed': False}
    response = client.post('/api/v1/auth/register', json=payload)
    assert response.status_code == 201, response.text
    rows = db_session.scalars(select(AccountConsentEvent)).all()
    assert {(r.purpose, r.action) for r in rows} == {('terms','accepted'), ('privacy','acknowledged')} | ({('research','granted')} if research else set())
    assert all(r.recorded_at and r.version == 'TEST-v1' and r.document_sha256 == active_policy[r.purpose].document_sha256 for r in rows)
    assert db_session.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 0
    assert db_session.scalar(select(func.count()).select_from(RefreshToken)) == 1


def test_evidence_failure_rolls_back_user_and_tokens(db_session, active_policy, monkeypatch):
    def failed_record(*args):
        raise RuntimeError('TEST ONLY simulated evidence write failure')
    monkeypatch.setattr(AccountConsentService, 'record', failed_record)
    with pytest.raises(RuntimeError):
        AuthService(db_session).register(UserCreateRequest(**registration(active_policy)))
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0
    assert db_session.scalar(select(func.count()).select_from(RefreshToken)) == 0


def test_withdrawal_is_authenticated_idempotent_and_preserves_history(client, db_session, active_policy, user_factory, auth_headers_for_user):
    response = client.post('/api/v1/auth/register', json=registration(active_policy, True))
    headers = {'Authorization': 'Bearer ' + response.json()['access_token']}
    assert client.post('/api/v1/account-terms/research/withdraw').status_code == 401
    other = auth_headers_for_user(user_factory())
    assert client.post('/api/v1/account-terms/research/withdraw', headers=other).status_code == 200
    # Optional withdrawal remains usable even if signup rollout is switched off.
    settings.REGISTRATION_CONSENT_ENABLED = False
    for _ in range(2):
        assert client.post('/api/v1/account-terms/research/withdraw', headers=headers).json() == {'research_consent': False}
    history = client.get('/api/v1/account-terms/history', headers=headers).json()['items']
    assert [r['action'] for r in history if r['purpose'] == 'research'] == ['withdrawn','granted']
    assert client.get('/api/v1/account-terms/history', headers=other).json()['items'] == []


def test_db_history_and_publication_are_immutable(db_session, active_policy):
    user = UserService(db_session).create_user(UserCreateRequest(**registration(active_policy, True)))
    for statement in (update(AccountDocument).where(AccountDocument.id == active_policy['terms'].id).values(content_bytes=b'tampered'),
                      delete(AccountDocument).where(AccountDocument.id == active_policy['terms'].id),
                      update(AccountConsentEvent).values(action='withdrawn'), delete(AccountConsentEvent)):
        with pytest.raises(DBAPIError): db_session.execute(statement)
        db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 3


def test_version_change_rejects_stale_consent_and_preserves_prior_evidence(client, db_session, active_policy, monkeypatch):
    assert client.post('/api/v1/auth/register', json=registration(active_policy, True)).status_code == 201
    service = AccountConsentService(db_session)
    doc = service.create_draft(purpose='terms', version='TEST-v2', body=b'TEST FIXTURE v2\n',
        document_url='https://account.invalid/test/v2', summary=b'TEST SUMMARY v2\n')
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', lambda url: db_session.scalar(select(AccountDocument).where(AccountDocument.document_url == url)).content_bytes)
    service.activate(document_ids={'terms': doc.id, 'privacy': active_policy['privacy'].id}, expected_generation=1,
        approver_identity='TEST ONLY', approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
    assert client.post('/api/v1/auth/register', json=registration(active_policy)).status_code == 409
    metadata = client.get('/api/v1/account-terms/registration').json()
    assert metadata['generation'] == 2 and metadata['documents']['terms']['version'] == 'TEST-v2'
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 3
    user_id = db_session.scalar(select(User.id))
    service.withdraw_research(user_id)  # Withdrawal references the superseded research document.
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 4


def test_unapproved_configuration_fails_closed(client, monkeypatch):
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', True)
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    assert client.get('/api/v1/account-terms/registration').status_code == 503
    assert client.post('/api/v1/auth/register', json=registration()).status_code == 503


def test_draft_marked_document_cannot_be_activated(db_session, monkeypatch):
    service = AccountConsentService(db_session)
    docs = {p: service.create_draft(purpose=p, version='draft', body=b'DRAFT -- NOT EFFECTIVE\n',
        document_url=f'https://account.invalid/{p}', summary=b'DRAFT summary\n') for p in ('terms','privacy')}
    with pytest.raises(ValueError, match='Draft-labelled'):
        service.activate(document_ids={k:d.id for k,d in docs.items()}, expected_generation=0,
            approver_identity='TEST ONLY', approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
    assert db_session.get(AccountPolicy, 1).generation == 0


def test_admin_cannot_accept_on_behalf_of_new_user(client, active_policy, user_factory, auth_headers_for_user):
    from app.models.user import UserRole
    headers = auth_headers_for_user(user_factory(role=UserRole.ADMIN))
    assert client.post('/api/v1/admin/users', json=registration(), headers=headers).status_code == 409


@pytest.mark.parametrize('purpose', ['terms', 'privacy'])
def test_active_content_corruption_fails_closed(client, db_session, active_policy, purpose):
    # Simulate storage corruption outside the supported writer; ordinary writes are guarded.
    db_session.execute(text('DROP TRIGGER account_v1_document_update'))
    db_session.execute(update(AccountDocument).where(AccountDocument.id == active_policy[purpose].id).values(content_bytes=b'CORRUPTED TEST ONLY'))
    db_session.commit()
    assert client.get('/api/v1/account-terms/registration').status_code == 503
    assert client.post('/api/v1/auth/register', json=registration(active_policy)).status_code == 503
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_active_policy_takes_precedence_over_draft_preview(client, active_policy, monkeypatch):
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    metadata = client.get('/api/v1/account-terms/registration').json()
    assert metadata['mode'] == 'active'
    assert metadata['documents']['terms']['version'] == 'TEST-v1'
    assert metadata['documents']['privacy']['version'] == 'TEST-v1'
    assert metadata['documents']['privacy']['content'] == active_policy['privacy'].content_bytes.decode()


def test_boolean_consent_cannot_be_coerced_from_strings(client, active_policy):
    payload = registration(active_policy)
    payload['account_consents']['terms']['confirmed'] = 'true'
    assert client.post('/api/v1/auth/register', json=payload).status_code == 422

@pytest.mark.parametrize('path', ['/api/v1/auth/register', '/api/v1/users'])
def test_activated_policy_cannot_be_bypassed_by_disabling_readiness_flag(client, active_policy, monkeypatch, path):
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', False)
    assert client.get('/api/v1/account-terms/registration').json()['mode'] == 'active'
    assert client.post(path, json=registration()).status_code == 409
    assert client.post(path, json=registration(active_policy)).status_code == 201


LEGAL_DIR = Path(__file__).resolve().parents[2] / 'docs/legal'
PRIVACY_FILE = 'privacy-policy-v1.0-draft.md'
PRIVACY_SHA256 = '4369fb029bff58979f82678a58a38a62ffc6cc2360b4324398055980cd6d9c6d'


def test_privacy_source_is_the_complete_pinned_option_a_draft():
    import re
    body = (LEGAL_DIR / PRIVACY_FILE).read_bytes()
    source = body.decode('utf-8')
    assert hashlib.sha256(body).hexdigest() == PRIVACY_SHA256
    assert re.findall(r'^## (\d+)\.', source, re.MULTILINE) == [str(n) for n in range(1, 13)]
    assert '**Trạng thái:** Dự thảo – Chưa có hiệu lực' in source
    assert 'không lưu trữ ảnh hoặc video camera của phiên mua hàng.' in source
    assert 'Không phải mọi khung hình được thu nhận đều được AI thực hiện suy luận.' in source
    assert 'Việc truyền hình ảnh trực tiếp không đồng nghĩa với việc hệ thống lưu ảnh hoặc video' in source
    assert 'không được thiết kế để nhận diện khuôn mặt' in source
    assert '[Thời hạn cần xác nhận và công bố]' in source
    assert '**Vị trí máy chủ và hạ tầng xử lý:** [Cần xác nhận].' in source
    assert 'HTTPS/TLS' in source and 'phải được xác minh trước khi công bố' in source


@pytest.mark.parametrize('failure', ['missing', 'corrupt', 'manifest_missing', 'invalid_utf8', 'unlabelled'])
def test_privacy_preview_fails_closed_without_touching_storage(client, db_session, monkeypatch, tmp_path, failure):
    import shutil
    import app.services.registration_preview as preview
    for name in ('draft-manifest.json', 'terms-of-use-v1.1-draft.md',
                 'terms-registration-summary-v1.1-draft.md', PRIVACY_FILE):
        shutil.copyfile(LEGAL_DIR / name, tmp_path / name)
    manifest = json.loads((tmp_path / 'draft-manifest.json').read_text())
    if failure == 'missing':
        (tmp_path / PRIVACY_FILE).unlink()
    elif failure == 'corrupt':
        (tmp_path / PRIVACY_FILE).write_text('DỰ THẢO — altered')
    elif failure == 'manifest_missing':
        del manifest[PRIVACY_FILE]
    else:
        body = b'\xff\n' if failure == 'invalid_utf8' else b'TEST ONLY no label\n'
        (tmp_path / PRIVACY_FILE).write_bytes(body)
        manifest[PRIVACY_FILE] = hashlib.sha256(body).hexdigest()
    (tmp_path / 'draft-manifest.json').write_text(json.dumps(manifest))
    monkeypatch.setattr(preview, 'LEGAL_DIR', tmp_path)
    monkeypatch.setattr(settings, 'REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True)
    response = client.get('/api/v1/account-terms/registration')
    assert response.status_code == 503
    assert db_session.scalar(select(func.count()).select_from(AccountDocument)) == 0
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0
    # Preview loading failures do not change legacy registration when no policy is effective.
    assert client.post('/api/v1/auth/register', json=registration()).status_code == 201
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0


def test_supplied_vietnamese_privacy_draft_cannot_be_activated(db_session, monkeypatch):
    service = AccountConsentService(db_session)
    terms = service.create_draft(purpose='terms', version='TEST ONLY', body=b'TEST TERMS ONLY\n',
        document_url='https://account.invalid/terms', summary=b'TEST SUMMARY ONLY\n')
    privacy = service.create_draft(purpose='privacy', version='1.0-draft',
        body=(LEGAL_DIR / PRIVACY_FILE).read_bytes(), document_url='https://account.invalid/privacy')
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', lambda url: terms.content_bytes)
    with pytest.raises(ValueError, match='Draft-labelled'):
        service.activate(document_ids={'terms': terms.id, 'privacy': privacy.id}, expected_generation=0,
            approver_identity='TEST ONLY', approval_reference='TEST ONLY',
            approval_timestamp=datetime.now(timezone.utc))
    assert db_session.get(AccountPolicy, 1).generation == 0
    assert privacy.status == 'DRAFT'
    # A forged APPROVED metadata value cannot turn the unchanged draft into valid content.
    privacy.status = 'APPROVED'
    with pytest.raises(TermsConsentError):
        service.verify(privacy)
    db_session.rollback()


def test_privacy_only_version_change_rejects_stale_proof_and_preserves_history(client, db_session, active_policy, monkeypatch):
    assert client.post('/api/v1/auth/register', json=registration(active_policy)).status_code == 201
    service = AccountConsentService(db_session)
    privacy = service.create_draft(purpose='privacy', version='TEST-privacy-v2', body=b'TEST PRIVACY v2 ONLY\n',
        document_url='https://account.invalid/test/privacy/v2')
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', lambda url: db_session.scalar(
        select(AccountDocument).where(AccountDocument.document_url == url)).content_bytes)
    service.activate(document_ids={'terms': active_policy['terms'].id, 'privacy': privacy.id}, expected_generation=1,
        approver_identity='TEST ONLY', approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
    metadata = client.get('/api/v1/account-terms/registration').json()
    assert metadata['documents']['terms']['version'] == 'TEST-v1'
    assert metadata['documents']['privacy']['version'] == 'TEST-privacy-v2'
    stale = registration(active_policy)
    stale['account_consents']['generation'] = 2
    assert client.post('/api/v1/auth/register', json=stale).status_code == 409
    fresh = registration({'terms': active_policy['terms'], 'privacy': privacy})
    fresh['account_consents']['generation'] = 2
    assert client.post('/api/v1/auth/register', json=fresh).status_code == 201
    privacy_history = db_session.scalars(select(AccountConsentEvent).where(
        AccountConsentEvent.purpose == 'privacy').order_by(AccountConsentEvent.sequence)).all()
    assert [row.version for row in privacy_history] == ['TEST-v1', 'TEST-privacy-v2']
    assert all(row.action == 'acknowledged' and row.recorded_at for row in privacy_history)
