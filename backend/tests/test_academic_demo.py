"""Academic acknowledgements never become official approval/consent."""
import copy
from pathlib import Path
import sqlite3
import tempfile
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import main
from app.api.deps import get_db
from app.core.config import settings, Settings
from app.db.base import Base
from app.models.academic_demo import AcademicDemoEnvironment, AcademicDemoAcknowledgement
from app.models.user import User
from app.schemas.user import UserCreateRequest
from app.services.academic_demo_service import AcademicDemoService, demo_documents, validate_runtime
from app.services.terms_acceptance_service import TermsAcceptanceService
from app.services.terms_document_service import TermsConsentError
from app.services.user_service import UserService
from test_historical_migration_repairs import migrated_database
from test_session_finalization import checkout_case


@pytest.fixture
def demo(monkeypatch):
    with tempfile.TemporaryDirectory(prefix='grab-and-go-academic-demo-tests-', dir='/private/tmp') as folder:
        path = Path(folder) / 'runtime.db'
        engine = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread': False})
        @event.listens_for(engine, 'connect')
        def foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
        Base.metadata.create_all(engine)
        instance = uuid4()
        with Session(engine) as db:
            db.add(AcademicDemoEnvironment(id=1, instance_id=instance, database_path=str(path)))
            db.commit()
        for key, value in dict(ACADEMIC_DEMO_MODE=True, RUNTIME_ENVIRONMENT='local_academic',
            ACADEMIC_DEMO_INSTANCE_ID=str(instance), DATABASE_URL=f'sqlite:///{path}', AUTO_CREATE_TABLES=False,
            DEBT_SETTLEMENT_ENABLED=False, AUTO_PAY_ON_FINALIZE=False, MIN_WALLET_BALANCE_TO_UNLOCK=10000,
            DEBT_PROCESSING_JOB_ENABLED=False, REGISTRATION_CONSENT_ENABLED=False,
            REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=False).items():
            monkeypatch.setattr(settings, key, value)
        monkeypatch.setattr(main, 'engine', engine)
        def db_override():
            with Session(engine, expire_on_commit=False) as db:
                yield db
        main.app.dependency_overrides[get_db] = db_override
        documents = demo_documents()
        proof = {'instance_id': str(instance), 'research_optional': False, **{
            p: {'version': documents[p]['version'], 'document_sha256': documents[p]['document_sha256'], 'confirmed': True}
            for p in ('terms', 'privacy', 'purchase')}}
        payload = dict(email='academic@example.com', full_name='Nghiên cứu Demo', password='StrongPass123',
                       demo_acknowledgements=proof)
        yield engine, payload
        engine.dispose()


def counts(engine):
    with engine.connect() as db:
        return {name: db.scalar(text(f'SELECT count(*) FROM {name}')) for name in
            ('users','academic_demo_acknowledgements','account_documents','account_consent_events',
             'terms_documents','terms_consent_evidence','terms_acceptances','wallet_transactions','debts')}


@pytest.mark.parametrize('research', [False, True])
def test_registration_login_readable_documents_and_separate_history(demo, research):
    engine, payload = demo
    payload['demo_acknowledgements']['research_optional'] = research
    with TestClient(main.app) as client:
        response = client.get('/api/v1/account-terms/registration')
        assert response.status_code == 200
        data = response.json()
        assert data['mode'] == 'demo' and data['legal_consent'] is False
        assert all(d['status'] == 'DRAFT' and 'document_url' not in d for d in data['documents'].values())
        created = client.post('/api/v1/auth/register', json=payload)
        assert created.status_code == 201, created.text
        headers = {'Authorization': 'Bearer ' + created.json()['access_token']}
        login = client.post('/api/v1/auth/login', json={'email': payload['email'], 'password': payload['password']})
        assert login.status_code == 200
        assert client.get('/api/v1/account-terms/history', headers=headers).json()['items'] == []
        assert client.get('/api/v1/terms/history', headers=headers).json()['items'] == []
        history = client.get('/api/v1/academic-demo/acknowledgements', headers=headers).json()
        assert history['legal_consent'] is False and len(history['items']) == 3 + research
        current = client.get('/api/v1/terms/current').json()
        assert current['approved_document'] is None and current['mode'] == 'demo'
        acceptance = client.get('/api/v1/terms/acceptance', headers=headers).json()
        assert acceptance['accepted'] is False and acceptance['acceptance'] is None
        assert acceptance['demo_acknowledged'] is True
        # Repeated acknowledgement is idempotent and never official consent.
        for _ in range(2):
            assert client.post('/api/v1/academic-demo/acknowledgements', headers=headers,
                               json=payload['demo_acknowledgements']).status_code == 200
        assert client.post('/api/v1/auth/register', json=payload).status_code == 409
    result = counts(engine)
    assert result.pop('users') == 1
    assert result.pop('academic_demo_acknowledgements') == 3 + research
    assert not any(result.values())


@pytest.mark.parametrize('change', ['missing', 'unchecked_terms', 'unchecked_privacy', 'unchecked_purchase',
    'hash', 'version', 'instance', 'official', 'invalid_email', 'invalid_password', 'boolean_string'])
def test_invalid_registration_has_no_side_effects(demo, change):
    engine, payload = demo
    proof = payload['demo_acknowledgements']
    if change == 'missing':
        del payload['demo_acknowledgements']
    elif change.startswith('unchecked_'):
        proof[change.removeprefix('unchecked_')]['confirmed'] = False
    elif change == 'hash':
        proof['privacy']['document_sha256'] = '0' * 64
    elif change == 'version':
        proof['purchase']['version'] = 'old-version'
    elif change == 'instance':
        proof['instance_id'] = str(uuid4())
    elif change == 'official':
        payload['terms_version'] = 'fake-approved'
    elif change == 'invalid_email':
        payload['email'] = 'invalid'
    elif change == 'invalid_password':
        payload['password'] = 'short'
    else:
        proof['privacy']['confirmed'] = 'true'
    with TestClient(main.app) as client:
        response = client.post('/api/v1/auth/register', json=payload)
        assert response.status_code in (409, 422), response.text
    assert not any(counts(engine).values())


@pytest.mark.parametrize('setting,value', [('RUNTIME_ENVIRONMENT', 'production'),
    ('ACADEMIC_DEMO_INSTANCE_ID', str(uuid4())), ('AUTO_CREATE_TABLES', True),
    ('DEBT_PROCESSING_JOB_ENABLED', True), ('MIN_WALLET_BALANCE_TO_UNLOCK', 50000),
    ('REGISTRATION_CONSENT_ENABLED', True), ('REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED', True),
    ('DATABASE_URL', 'sqlite:////private/tmp/production.db'), ('ACADEMIC_DEMO_MODE', False)])
def test_production_or_misconfigured_runtime_refuses_startup(demo, monkeypatch, setting, value):
    monkeypatch.setattr(settings, setting, value)
    with pytest.raises(TermsConsentError):
        with TestClient(main.app):
            pytest.fail('Unsafe runtime started')


def test_demo_request_cannot_bypass_official_registration(client, monkeypatch):
    monkeypatch.setattr(settings, 'ACADEMIC_DEMO_MODE', False)
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', True)
    docs = demo_documents()
    payload = dict(email='forbidden@example.com', full_name='TEST ONLY', password='StrongPass123',
        demo_acknowledgements={'instance_id': str(uuid4()), **{p: {'version': docs[p]['version'],
            'document_sha256': docs[p]['document_sha256'], 'confirmed': True} for p in ('terms','privacy','purchase')}})
    response = client.post('/api/v1/auth/register', json=payload)
    assert response.status_code == 409 and response.json()['error']['code'] == 'ACADEMIC_DEMO_DISABLED'
    assert client.post('/api/v1/auth/register', json={k:v for k,v in payload.items() if k != 'demo_acknowledgements'}).status_code == 503


def test_no_demo_flag_by_default():
    config = Settings(_env_file=None)
    assert config.ACADEMIC_DEMO_MODE is False and config.RUNTIME_ENVIRONMENT == 'production'


def test_existing_official_documents_refuse_demo_even_if_unapproved(demo):
    engine, _ = demo
    from app.services.account_consent_service import AccountConsentService
    with Session(engine) as db:
        AccountConsentService(db).create_draft(purpose='terms', version='TEST', body=b'TEST ONLY\n',
                                              document_url='https://test.invalid/terms')
        db.commit()
    with pytest.raises(TermsConsentError):
        with TestClient(main.app):
            pytest.fail('Official document registry was bypassed')


def test_tampered_local_document_blocks_loading_and_registration(demo, monkeypatch, tmp_path):
    engine, payload = demo
    from app.services import academic_demo_service as service
    monkeypatch.setattr(service, 'DOCUMENT_ROOT', tmp_path)
    with TestClient(main.app) as client:
        assert client.get('/api/v1/account-terms/registration').status_code == 503
        assert client.post('/api/v1/auth/register', json=payload).status_code == 503
    assert not any(counts(engine).values())


def test_demo_write_failure_rolls_back_user_and_history(demo, monkeypatch):
    engine, payload = demo
    original = AcademicDemoService.record
    def fail_after_write(self, user_id, prepared):
        original(self, user_id, prepared)
        raise RuntimeError('simulated failure before commit')
    monkeypatch.setattr(AcademicDemoService, 'record', fail_after_write)
    with Session(engine) as db:
        with pytest.raises(RuntimeError):
            UserService(db).create_user(UserCreateRequest(**payload))
        db.rollback()
    assert not any(counts(engine).values())


def test_version_change_invalidates_only_demo_eligibility(demo, monkeypatch):
    engine, payload = demo
    with Session(engine) as db:
        user = UserService(db).create_user(UserCreateRequest(**payload))
        assert TermsAcceptanceService(db).is_current_accepted(user.id)
        assert TermsAcceptanceService(db).get_current(user.id) is None
        updated = copy.deepcopy(demo_documents())
        updated['purchase']['version'] += '-v2'
        monkeypatch.setattr('app.services.academic_demo_service.demo_documents', lambda: updated)
        assert not TermsAcceptanceService(db).is_current_accepted(user.id)
        assert len(db.scalars(select(AcademicDemoAcknowledgement)).all()) == 3
        with pytest.raises(TermsConsentError):
            AcademicDemoService(db).prepare(UserCreateRequest(**payload).demo_acknowledgements)


def test_demo_history_is_append_only_and_owner_scoped(demo):
    engine, payload = demo
    with TestClient(main.app) as client:
        first = client.post('/api/v1/auth/register', json=payload)
        payload['email'] = 'other@example.com'
        second = client.post('/api/v1/auth/register', json=payload)
        assert first.status_code == second.status_code == 201
        headers = {'Authorization': 'Bearer ' + second.json()['access_token']}
        assert len(client.get('/api/v1/academic-demo/acknowledgements', headers=headers).json()['items']) == 3
    for operation in ('UPDATE academic_demo_acknowledgements SET version=\'altered\'', 'DELETE FROM academic_demo_acknowledgements'):
        with Session(engine) as db, pytest.raises(IntegrityError, match='immutable'):
            db.execute(text(operation))


def test_optional_demo_research_withdrawal_is_separate_idempotent_and_does_not_block(demo):
    engine, payload = demo
    payload['demo_acknowledgements']['research_optional'] = True
    with TestClient(main.app) as client:
        response = client.post('/api/v1/auth/register', json=payload)
        headers = {'Authorization': 'Bearer ' + response.json()['access_token']}
        for _ in range(2):
            assert client.post('/api/v1/academic-demo/research/withdraw', headers=headers).json() == {
                'legal_consent': False, 'research_demo_preference': False}
        history = client.get('/api/v1/academic-demo/acknowledgements', headers=headers).json()['items']
        assert len(history) == 5 and history[-1]['action'] == 'demo_withdrawn'
        assert client.get('/api/v1/terms/acceptance', headers=headers).json()['demo_acknowledged'] is True
        assert client.get('/api/v1/account-terms/history', headers=headers).json()['items'] == []


def test_demo_cannot_use_memory_or_an_unmarked_database(demo):
    with Session(create_engine('sqlite://')) as db, pytest.raises(TermsConsentError):
        validate_runtime(db)


def test_demo_migration_is_additive_and_never_seeds_acknowledgements(migrated_database):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from test_historical_migration_repairs import upgrade, downgrade
    engine, _ = migrated_database
    upgrade(migrated_database, '20261019_0020')
    with Session(engine) as db:
        user = User(email='migration-demo@example.com', full_name='TEST ONLY', password_hash='TEST ONLY')
        db.add(user)
        db.commit()
        user_id = user.id
    upgrade(migrated_database, '20261022_0021')
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM academic_demo_environment')) == 0
        assert db.scalar(text('SELECT count(*) FROM academic_demo_acknowledgements')) == 0
        assert compare_metadata(MigrationContext.configure(db, opts={'compare_type': True, 'compare_server_default': True,
            'include_object': lambda obj,name,kind,reflected,compare_to: kind != 'table' or name in {
                'academic_demo_environment','academic_demo_acknowledgements'}}), Base.metadata) == []
    downgrade(migrated_database, '20261019_0020')
    with Session(engine) as db:
        assert db.get(User, user_id).email == 'migration-demo@example.com'
    upgrade(migrated_database, '20261022_0021')
    with Session(engine) as db:
        db.add(AcademicDemoEnvironment(id=1, instance_id=uuid4(), database_path='TEST ONLY'))
        db.commit()
    with pytest.raises(RuntimeError, match='history exists'):
        downgrade(migrated_database, '20261019_0020')


def test_copy_migration_preserves_source_and_existing_data(migrated_database, monkeypatch):
    engine, _ = migrated_database
    if engine.dialect.name != 'sqlite':
        pytest.skip('Demo is SQLite-only')
    from test_historical_migration_repairs import upgrade
    from app.cli.academic_demo import prepare
    upgrade(migrated_database, '20261019_0020')
    with Session(engine) as db:
        db.add(User(email='preserve@example.com', full_name='TEST ONLY', password_hash='TEST ONLY'))
        db.commit()
    source = Path(engine.url.database)
    before = source.read_bytes()
    folder = prepare(source)
    assert source.read_bytes() == before
    with sqlite3.connect(folder / 'runtime.db') as db:
        assert db.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '20261022_0021'
        assert db.execute('SELECT email FROM users').fetchall() == [('preserve@example.com',)]
        assert db.execute('SELECT count(*) FROM academic_demo_acknowledgements').fetchone()[0] == 0
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    # Keep the copy for evidence; no source data, approval or consent is changed.


@pytest.fixture
def demo_checkout(checkout_case, demo, monkeypatch):
    """Copy only synthetic fixture data into the guarded demo SQLite runtime."""
    from app.models.product import Product
    from app.models.cabinet_inventory import CabinetInventory
    from app.models.wallet import Wallet
    c = checkout_case
    engine, payload = demo
    engine.dispose()
    source = c['db_session']
    source.commit()
    with sqlite3.connect(engine.url.database) as target:
        source.connection().connection.driver_connection.backup(target)
    source.rollback()
    with Session(engine) as db:
        db.add(AcademicDemoEnvironment(id=1, instance_id=UUID(payload['demo_acknowledgements']['instance_id']),
                                      database_path=engine.url.database))
        db.flush()
        service = AcademicDemoService(db)
        service.record(c['user'].id, service.prepare(UserCreateRequest(**payload).demo_acknowledgements))
        db.get(Wallet, c['wallet'].id).balance = 50000
        db.scalar(select(Product).where(Product.sku == 'milo_180ml')).unit_price = 13000
        db.scalar(select(CabinetInventory).where(CabinetInventory.cabinet_id == c['cabinet'].id,
                                                CabinetInventory.sku == 'milo_180ml')).unit_price = 13000
        db.commit()
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', True)
    monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    assert c['product'](quantity=4).status_code == 201
    assert c['product'](2, 'interaction-2', quantity=1).status_code == 201
    c['demo_body'] = c['body'](['interaction-1', 'interaction-2'], version=2, quantity=5)
    c['close']()
    return c, engine


def test_demo_partial_settlement_idempotency_repayment_and_unlock_guards(demo_checkout):
    from app.core.security import create_access_token
    from app.models.order import Order
    from app.models.wallet import Wallet
    from app.models.debt import Debt
    from app.models.shopping_session import ShoppingSession
    from app.models.wallet_transaction import WalletTransaction, WalletTransactionType
    c, engine = demo_checkout
    first = c['final'](c['demo_body'])
    assert first.status_code == 200, first.text
    ack = first.json()
    assert (ack['settlement_state'], ack['charged'], ack['debt_original'], ack['wallet_balance_after']) == ('SETTLED_WITH_DEBT', 50000, 15000, 0)
    assert c['final'](c['demo_body']).json() == ack
    headers = {'Authorization': 'Bearer ' + create_access_token(str(c['user'].id))}
    def unlock():
        return c['client'].post('/api/v1/sessions/request-unlock', headers=headers,
                               json={'cabinet_code': c['cabinet'].cabinet_code})
    assert unlock().status_code == 409
    topup_headers = {**headers, 'Idempotency-Key': 'demo-topup-test-only'}
    for _ in range(2):
        paid = c['client'].post(f"/api/v1/wallets/users/{c['user'].id}/topup", headers=topup_headers, json={'amount':'25000'})
        assert paid.status_code == 200, paid.text
    with Session(engine) as db:
        assert db.get(Wallet, c['wallet'].id).balance == 10000
        assert db.scalar(select(Debt)).remaining_amount == 0
        assert db.scalar(select(Order)).payment_status.value == 'paid'
        assert db.get(ShoppingSession, c['session'].id).status.value == 'completed'
        purchases = db.scalars(select(WalletTransaction).where(WalletTransaction.transaction_type == WalletTransactionType.PURCHASE)).all()
        assert len(purchases) == 1 and purchases[0].amount == 50000
    assert unlock().status_code == 201
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM terms_consent_evidence')) == 0
        assert db.scalar(text('SELECT count(*) FROM account_consent_events')) == 0


def test_demo_review_required_never_moves_wallet_or_creates_debt(demo_checkout):
    c, engine = demo_checkout
    body = c['demo_body']
    body.update(final_status='REVIEW_REQUIRED', reconcile_status='REVIEW_REQUIRED')
    response = c['final'](body)
    assert response.json()['ack_state'] == 'REVIEW_REQUIRED'
    result = counts(engine)
    assert result['debts'] == result['wallet_transactions'] == 0
    with engine.connect() as db:
        assert db.scalar(text('SELECT balance FROM wallets')) == 50000
