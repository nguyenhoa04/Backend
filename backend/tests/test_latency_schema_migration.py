import importlib.util
from pathlib import Path
import json

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
import pytest

spec = importlib.util.spec_from_file_location('latency_migration', Path(__file__).parents[1] / 'migrations/versions/20261006_0014_onset_cart_version.py')
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def old_schema(connection):
    connection.execute(text('CREATE TABLE device_events (id TEXT PRIMARY KEY, event_type TEXT, payload_json JSON)'))
    connection.execute(text('CREATE TABLE session_carts (id TEXT PRIMARY KEY, session_id TEXT, snapshot_version TEXT)'))
    connection.execute(text("INSERT INTO session_carts VALUES ('cart', 'session', 'event:old')"))


def test_upgrade_backfills_identities_and_version_and_downgrades(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "migration.db"}')
    with engine.begin() as connection:
        old_schema(connection)
        connection.execute(text("INSERT INTO device_events VALUES ('first', 'product_interaction', :body)"), {'body': json.dumps({'event_id': 'old'})})
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()
        assert connection.execute(text('SELECT event_id FROM device_events')).scalar() == 'old'
        assert connection.execute(text('SELECT cart_version FROM session_carts')).scalar() == 1
        with pytest.raises(IntegrityError):
            connection.execute(text("INSERT INTO device_events VALUES ('duplicate', 'product_interaction', '{}', 'old')"))
        with Operations.context(context):
            migration.downgrade()
        assert 'cart_version' not in {row[1] for row in connection.execute(text('PRAGMA table_info(session_carts)'))}
    engine.dispose()


def test_migration_refuses_duplicate_history_before_changing_schema(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "duplicates.db"}')
    with engine.begin() as connection:
        old_schema(connection)
        for identity in ('a', 'b'):
            connection.execute(text("INSERT INTO device_events VALUES (:id, 'product_interaction', :body)"), {'id': identity, 'body': json.dumps({'event_id': 'same'})})
        with Operations.context(MigrationContext.configure(connection)), pytest.raises(RuntimeError, match='Review duplicate'):
            migration.upgrade()
        assert 'event_id' not in {row[1] for row in connection.execute(text('PRAGMA table_info(device_events)'))}
    engine.dispose()
