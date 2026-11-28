"""Additive migration rehearsals against disposable SQLite/PostgreSQL databases."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.account_consent import AccountConsentEvent, AccountPolicy
from app.models.user import User
from app.services.account_consent_service import AccountConsentService
from test_historical_migration_repairs import migrated_database, upgrade, downgrade


def test_additive_account_migration_and_safe_empty_downgrade(migrated_database):
    engine, _ = migrated_database
    upgrade(migrated_database, '20261017_0019')
    user_id = uuid4()
    with Session(engine) as db:
        db.add(User(id=user_id, email='preserved@example.com', full_name='TEST ONLY', password_hash='TEST ONLY'))
        db.commit()
        before = db.execute(select(User.__table__)).all()
    upgrade(migrated_database, '20261019_0020')
    upgrade(migrated_database, '20261019_0020')
    with engine.connect() as connection:
        assert connection.scalar(text('SELECT version_num FROM alembic_version')) == '20261019_0020'
        assert compare_metadata(MigrationContext.configure(connection, opts={'compare_type':True, 'compare_server_default': True, 'include_object': lambda obj,name,kind,reflected,compare_to: kind != 'table' or name in {'account_documents','account_policy','account_consent_events'}}), Base.metadata) == []
        assert connection.scalar(text('SELECT count(*) FROM account_documents')) == 0
        assert connection.scalar(text('SELECT count(*) FROM account_consent_events')) == 0
    with Session(engine) as db:
        assert db.execute(select(User.__table__)).all() == before
        assert db.get(AccountPolicy, 1).generation == 0
    downgrade(migrated_database, '20261017_0019')
    assert 'account_documents' not in inspect(engine).get_table_names()
    with Session(engine) as db:
        assert db.execute(select(User.__table__)).all() == before
    upgrade(migrated_database, '20261019_0020')


def test_migrated_history_refuses_downgrade_and_uses_real_guards(migrated_database, monkeypatch):
    engine, _ = migrated_database
    upgrade(migrated_database, '20261019_0020')
    with Session(engine) as db:
        service = AccountConsentService(db)
        body = b'TEST FIXTURE ONLY\n'
        docs = {p: service.create_draft(purpose=p, version='TEST-v1', body=body,
            document_url=f'https://account.invalid/{p}', summary=body if p == 'terms' else None)
            for p in ('terms','privacy')}
        monkeypatch.setattr('app.services.account_consent_service.fetch_document', lambda _:body)
        service.activate(document_ids={k:d.id for k,d in docs.items()}, expected_generation=0,
            approver_identity='TEST ONLY', approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
        user = User(id=uuid4(),email='evidence@example.com',full_name='TEST ONLY',password_hash='TEST ONLY')
        db.add(user); db.flush()
        service.record(user.id, [(docs['terms'],'accepted'),(docs['privacy'],'acknowledged')]); db.commit()
    with pytest.raises(RuntimeError, match='history exists'):
        downgrade(migrated_database, '20261017_0019')
    with Session(engine) as db:
        assert len(db.scalars(select(AccountConsentEvent)).all()) == 2


def test_registration_holds_policy_lock_until_atomic_commit(migrated_database, monkeypatch):
    from sqlalchemy.exc import DBAPIError
    from app.core.config import settings
    from app.services.user_service import UserService
    from app.schemas.user import UserCreateRequest
    engine, _ = migrated_database
    upgrade(migrated_database, '20261019_0020')
    monkeypatch.setattr(settings, 'REGISTRATION_CONSENT_ENABLED', True)
    body = b'TEST FIXTURE ONLY\n'
    monkeypatch.setattr('app.services.account_consent_service.fetch_document', lambda _: body)
    with Session(engine) as db:
        service = AccountConsentService(db)
        docs = {p: service.create_draft(purpose=p, version='TEST-v1', body=body,
            document_url=f'https://account.invalid/{p}', summary=body if p == 'terms' else None)
            for p in ('terms','privacy')}
        service.activate(document_ids={k:d.id for k,d in docs.items()}, expected_generation=0,
            approver_identity='TEST ONLY', approval_reference='TEST ONLY', approval_timestamp=datetime.now(timezone.utc))
        payload = UserCreateRequest(email='locked@example.com', full_name='TEST ONLY', password='StrongPass123',
            account_consents={'generation':1, **{p:{'version':d.version,
                'document_sha256':d.document_sha256,'confirmed':True} for p,d in docs.items()}})
        UserService(db).create_user(payload, commit=False)
        with Session(engine) as probe:
            with pytest.raises(DBAPIError):
                if engine.dialect.name == 'postgresql':
                    probe.execute(select(AccountPolicy).where(AccountPolicy.id == 1).with_for_update(nowait=True))
                else:
                    probe.execute(text('PRAGMA busy_timeout=0'))
                    probe.execute(text('BEGIN IMMEDIATE'))
            probe.rollback()
            if engine.dialect.name == 'sqlite':
                probe.execute(text('PRAGMA busy_timeout=5000'))
                probe.rollback()
        db.commit()
    with Session(engine) as db:
        assert len(db.scalars(select(AccountConsentEvent)).all()) == 2
