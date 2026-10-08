import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
import pytest


def test_checkout_upgrade_preserves_existing_rows_and_adds_uniqueness(tmp_path):
    spec = importlib.util.spec_from_file_location("checkout_migration", Path(__file__).parents[1] / "migrations/versions/20261008_0015_session_finalization.py")
    migration = importlib.util.module_from_spec(spec); spec.loader.exec_module(migration)
    engine = create_engine(f'sqlite:///{tmp_path / "checkout-migration.db"}')
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE shopping_sessions (id CHAR(32) PRIMARY KEY)'))
        conn.execute(text("INSERT INTO shopping_sessions VALUES ('s')"))
        conn.execute(text('CREATE TABLE device_events (id TEXT PRIMARY KEY, session_id CHAR(32), event_id TEXT UNIQUE)'))
        conn.execute(text("INSERT INTO device_events VALUES ('e','s','event-1')"))
        with Operations.context(MigrationContext.configure(conn)): migration.upgrade()
        assert conn.execute(text('SELECT checkout_version FROM shopping_sessions')).scalar() == 0
        assert conn.execute(text('SELECT event_id FROM device_events')).scalar() == 'event-1'
        conn.execute(text('UPDATE device_events SET interaction_sequence=1'))
        with pytest.raises(IntegrityError):
            conn.execute(text("INSERT INTO device_events VALUES ('dup','s','event-2',1)"))
        assert 'session_finalizations' in inspect(conn).get_table_names()
        with Operations.context(MigrationContext.configure(conn)): migration.downgrade()
        assert 'session_finalizations' not in inspect(conn).get_table_names()
        assert conn.execute(text('SELECT event_id FROM device_events')).scalar() == 'event-1'
    engine.dispose()
