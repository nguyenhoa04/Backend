"""A data-preserving 0017 -> 0018 migration rehearsal in disposable databases."""
import importlib.util
import os
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Enum, MetaData, inspect, insert, select, update
from sqlalchemy.engine import make_url
import pytest

from app.models.debt import Debt
from app.models.order import Order
from test_debt_foundation import BACKEND, MIGRATION, REPAYMENT_MIGRATION, OLD_TABLES, schema_engine, seed_history, snapshot


SPEC = importlib.util.spec_from_file_location("partial_migration", BACKEND / "migrations/versions/20261016_0018_partial_payment.py")
PARTIAL_MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PARTIAL_MIGRATION)


def migrate(engine, operation):
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        operation()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_0018_upgrade_downgrade_and_history_guards(tmp_path, dialect):
    if dialect == "sqlite":
        url = f"sqlite:///{tmp_path / 'partial-schema.db'}"
    else:
        url = os.environ.get("DEBT_PARTIAL_MIGRATION_POSTGRES_URL")
        if not url:
            pytest.skip("Requires an explicitly supplied empty disposable PostgreSQL database")
        parsed = make_url(url)
        assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("debt_schema_test_")
    engine = schema_engine(url)
    try:
        assert not inspect(engine).get_table_names(), "Use an empty disposable test database only"
        old = MetaData()
        for table in OLD_TABLES:
            table.to_metadata(old)
        old.tables["orders"].c.payment_status.type = Enum("unpaid", "paid", "failed", "refunded", name="order_payment_status")
        if dialect == "postgresql":
            old.tables["orders"].c.payment_status.type.create(engine, checkfirst=True)
        old.create_all(engine)
        migrate(engine, MIGRATION.upgrade)
        migrate(engine, REPAYMENT_MIGRATION.upgrade)
        with engine.begin() as conn:
            ids = seed_history(conn)
            before = snapshot(conn)
            constraints = inspect(conn).get_unique_constraints("wallet_transactions")
            if dialect == "postgresql":
                assert "partially_paid" not in next(t["labels"] for t in inspect(conn).get_enums() if t["name"] == "order_payment_status")
        migrate(engine, PARTIAL_MIGRATION.upgrade)
        migrate(engine, PARTIAL_MIGRATION.downgrade)
        migrate(engine, PARTIAL_MIGRATION.upgrade)
        with engine.begin() as conn:
            assert snapshot(conn) == before
            assert inspect(conn).get_unique_constraints("wallet_transactions") == constraints
            if dialect == "postgresql":
                assert "partially_paid" in next(t["labels"] for t in inspect(conn).get_enums() if t["name"] == "order_payment_status")
            conn.execute(update(Order).where(Order.id == ids["order"]).values(payment_status="partially_paid"))
        with pytest.raises(RuntimeError, match="downgrade refused"):
            migrate(engine, PARTIAL_MIGRATION.downgrade)
        with engine.begin() as conn:
            assert conn.execute(select(Order.payment_status)).scalar_one().value == "partially_paid"
            # Debt-backed zero-capture and fully recovered orders also need the
            # new retry guard, even when no PARTIALLY_PAID rows currently exist.
            conn.execute(update(Order).where(Order.id == ids["order"]).values(payment_status="unpaid"))
            conn.execute(insert(Debt).values(id=uuid4(), user_id=ids["user"], order_id=ids["order"],
                session_id=ids["session"], original_amount=60000, remaining_amount=60000, status="OPEN"))
            guard_before = snapshot(conn)
        with pytest.raises(RuntimeError, match="downgrade refused"):
            migrate(engine, PARTIAL_MIGRATION.downgrade)
        with engine.connect() as conn:
            assert snapshot(conn) == guard_before
            assert conn.execute(select(Debt.remaining_amount)).scalar_one() == 60000
    finally:
        engine.dispose()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_offline_downgrade_refuses_unverified_history(dialect):
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True})
    with Operations.context(context), pytest.raises(RuntimeError, match="online validation"):
        PARTIAL_MIGRATION.downgrade()
