"""Synthetic approvals stay exclusively in disposable test databases."""
from datetime import datetime, timezone
import json

import pytest
from sqlalchemy import func, select, text, update

from app.cli.account_documents import load_bundle, publish_bundle
from app.models.account_consent import AccountDocument, AccountConsentEvent, AccountPolicy
from app.models.verified_terms import TermsConsentEvidence
from app.models.user import User
from app.services.terms_document_service import content_hash, TermsConsentError
from terms_fixtures import publish_test_terms, TEST_HASH, TEST_CONTENT
from test_account_consent import active_policy, registration


@pytest.fixture
def bundle_manifest(tmp_path):
    manifest = {}
    for purpose in ('terms', 'privacy'):
        body = f'TEST FIXTURE ONLY — {purpose}\n'.encode()
        (tmp_path / f'{purpose}.txt').write_bytes(body)
        manifest[purpose] = dict(file=f'{purpose}.txt', version='TEST-v1',
            url=f'https://account.invalid/{purpose}', sha256=content_hash(body))
    summary = b'TEST SUMMARY ONLY\n'
    (tmp_path / 'summary.txt').write_bytes(summary)
    manifest['terms'].update(summary_file='summary.txt', summary_sha256=content_hash(summary))
    path = tmp_path / 'bundle.json'
    path.write_text(json.dumps(manifest))
    return path, manifest


@pytest.mark.parametrize('attack', ['terms_hash', 'privacy_hash', 'summary_hash', 'draft', 'missing_privacy'])
def test_manifest_rejects_unapproved_or_changed_inputs(bundle_manifest, attack):
    path, manifest = bundle_manifest
    if attack == 'missing_privacy':
        manifest.pop('privacy')
    elif attack == 'draft':
        body = 'DỰ THẢO — CHƯA CÓ HIỆU LỰC\n'.encode()
        (path.parent / 'privacy.txt').write_bytes(body)
        manifest['privacy']['sha256'] = content_hash(body)
    elif attack == 'summary_hash':
        manifest['terms']['summary_sha256'] = '0' * 64
    else:
        manifest[attack.removesuffix('_hash')]['sha256'] = '0' * 64
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        load_bundle(path)


@pytest.mark.parametrize('failure', [None, 'https_hash', 'stale_generation', 'http_url', 'missing_approval'])
def test_operator_publication_is_verified_and_atomic(db_session, bundle_manifest, monkeypatch, failure):
    path, _ = bundle_manifest
    bundle = load_bundle(path)
    bodies = {entry['document_url']: entry['body'] for entry in bundle.values()}
    monkeypatch.setattr('app.services.account_consent_service.fetch_document',
        lambda url: b'TAMPERED\n' if failure == 'https_hash' else bodies[url])
    if failure == 'http_url':
        bundle['privacy']['document_url'] = 'http://account.invalid/privacy'
    kwargs = dict(expected_generation=2 if failure == 'stale_generation' else 0,
        approver_identity='' if failure == 'missing_approval' else 'TEST ONLY',
        approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
    if failure:
        with pytest.raises((ValueError, TermsConsentError)):
            publish_bundle(db_session, bundle, **kwargs)
        db_session.rollback()
        assert db_session.scalar(select(func.count()).select_from(AccountDocument)) == 0
        assert db_session.get(AccountPolicy, 1).generation == 0
    else:
        publish_bundle(db_session, bundle, **kwargs)
        assert db_session.get(AccountPolicy, 1).generation == 1
        assert {d.status for d in db_session.scalars(select(AccountDocument))} == {'APPROVED'}
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0


@pytest.mark.parametrize('bad_purchase', [False, True])
def test_four_consents_use_independent_proofs_in_one_registration_transaction(
        client, db_session, active_policy, monkeypatch, bad_purchase):
    purchase = publish_test_terms(db_session)
    monkeypatch.setattr('app.services.terms_document_service.fetch_document', lambda _: TEST_CONTENT)
    payload = registration(active_policy, research=False)
    payload.update(terms_version=purchase.terms_version,
                   displayed_content_hash='0' * 64 if bad_purchase else TEST_HASH)
    response = client.post('/api/v1/auth/register', json=payload)
    assert response.status_code == (409 if bad_purchase else 201), response.text
    assert db_session.scalar(select(func.count()).select_from(User)) == (0 if bad_purchase else 1)
    assert db_session.scalar(select(func.count()).select_from(TermsConsentEvidence)) == (0 if bad_purchase else 1)
    decisions = db_session.scalars(select(AccountConsentEvent)).all()
    assert {(e.purpose, e.action) for e in decisions} == (
        set() if bad_purchase else {('terms', 'accepted'), ('privacy', 'acknowledged')})


def test_active_api_exposes_explicit_approval_and_exact_verified_bytes(client, active_policy):
    data = client.get('/api/v1/account-terms/registration').json()
    assert data['mode'] == 'active' and data['registration_required'] is True
    for purpose in ('terms', 'privacy', 'research'):
        doc = data['documents'][purpose]
        assert doc['status'] == 'APPROVED'
        assert doc['document_url'].startswith('https://')
        assert doc['content'].encode() == active_policy[purpose].content_bytes
        assert content_hash(doc['content'].encode()) == doc['document_sha256']


def test_broken_optional_research_cannot_block_or_produce_evidence(
        client, db_session, active_policy):
    # Simulate corruption outside the supported, immutable writer, only in memory.
    db_session.execute(text('DROP TRIGGER account_v1_document_update'))
    db_session.execute(update(AccountDocument).where(
        AccountDocument.id == active_policy['research'].id).values(content_bytes=b'CORRUPTED TEST ONLY'))
    db_session.commit()
    response = client.get('/api/v1/account-terms/registration')
    assert response.status_code == 200
    assert 'research' not in response.json()['documents']
    assert client.post('/api/v1/auth/register', json=registration(active_policy)).status_code == 201
    assert client.post('/api/v1/auth/register', json=registration(active_policy, research=True)).status_code == 503
    assert {e.purpose for e in db_session.scalars(select(AccountConsentEvent))} == {'terms', 'privacy'}


def test_publication_reuses_unchanged_privacy_without_rewriting_history(
        db_session, bundle_manifest, monkeypatch):
    path, _ = bundle_manifest
    bundle = load_bundle(path)
    bodies = {entry['document_url']: entry['body'] for entry in bundle.values()}
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', bodies.__getitem__)
    approval = dict(approver_identity='TEST ONLY', approval_reference='TEST ONLY',
                    approval_timestamp=datetime.now(timezone.utc))
    publish_bundle(db_session, bundle, expected_generation=0, **approval)
    privacy_id = db_session.get(AccountPolicy, 1).privacy_id
    old_terms_id = db_session.get(AccountPolicy, 1).terms_id
    bundle['terms'] = dict(bundle['terms'], version='TEST-v2', body=b'TEST FIXTURE ONLY v2\n',
                           document_url='https://account.invalid/terms-v2')
    bodies[bundle['terms']['document_url']] = bundle['terms']['body']
    publish_bundle(db_session, bundle, expected_generation=1, **approval)
    policy = db_session.get(AccountPolicy, 1)
    assert policy.generation == 2 and policy.privacy_id == privacy_id
    assert db_session.get(AccountDocument, old_terms_id).status == 'SUPERSEDED'
    assert db_session.scalar(select(func.count()).select_from(AccountDocument)) == 3
    assert db_session.scalar(select(func.count()).select_from(AccountConsentEvent)) == 0
