"""Rehearse only against new disposable databases; never erase recovery audit."""
import os
from decimal import Decimal
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Enum, MetaData, inspect, insert, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
import pytest

from app.db.base import Base
from app.models.debt import Debt
from app.models.wallet_transaction import WalletTransaction
from test_debt_foundation import (
    MIGRATION, REPAYMENT_MIGRATION, OLD_TABLES, NOW, acceptance, debt, reminder,
    repayment, schema_engine, seed_history, snapshot,
)


def run_migration(engine, operation):
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        operation()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
def test_populated_0016_upgrade_safe_downgrade_and_recovery_guard(tmp_path, dialect):
    if dialect == "sqlite":
        url = f"sqlite:///{tmp_path / 'repayment-migration.db'}"
    else:
        url = os.environ.get("DEBT_REPAYMENT_MIGRATION_POSTGRES_URL")
        if not url:
            pytest.skip("Requires an explicitly supplied empty disposable PostgreSQL database")
        parsed = make_url(url)
        assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("debt_schema_test_")
    engine = schema_engine(url)
    try:
        assert not inspect(engine).get_table_names(), "Use an empty disposable test database only"
        legacy = MetaData()
        for table in OLD_TABLES:
            table.to_metadata(legacy)
        legacy.tables["wallet_transactions"].c.transaction_type.type = Enum(
            "topup", "debit", "purchase", "refund", "adjustment", name="wallet_transaction_type",
        )
        if dialect == "postgresql":
            legacy.tables["wallet_transactions"].c.transaction_type.type.create(engine, checkfirst=True)
        legacy.create_all(engine)
        run_migration(engine, MIGRATION.upgrade)
        with engine.begin() as conn:
            ids = seed_history(conn)
            debt_id = debt(conn, ids, status="WRITTEN_OFF", written_off_at=NOW)
            reminder(conn, debt_id)
            acceptance(conn, ids)
            old_history = snapshot(conn)
            foundation_history = {name: conn.execute(select(Base.metadata.tables[name])).all()
                                  for name in ("debts", "terms_acceptances", "debt_reminder_events")}
            uniqueness = inspect(conn).get_unique_constraints("wallet_transactions")
            if dialect == "postgresql":
                assert "debt_repayment" not in next(t["labels"] for t in inspect(conn).get_enums() if t["name"] == "wallet_transaction_type")
        if dialect == "sqlite":
            # An interrupted/invalid rebuild must restore the populated parent
            # and child graph rather than leave a partially copied table.
            with pytest.raises(OperationalError):
                run_migration(engine, lambda: REPAYMENT_MIGRATION._replace_check("missing_column > 0"))
        run_migration(engine, REPAYMENT_MIGRATION.upgrade)
        # Safe downgrade when no recovery data needs the new schema; populated
        # debts, reminders, terms and historical ledger remain byte-for-byte equal.
        run_migration(engine, REPAYMENT_MIGRATION.downgrade)
        run_migration(engine, REPAYMENT_MIGRATION.upgrade)
        with engine.begin() as conn:
            assert snapshot(conn) == old_history
            for name, rows in foundation_history.items():
                assert conn.execute(select(Base.metadata.tables[name])).all() == rows
            assert inspect(conn).get_unique_constraints("wallet_transactions") == uniqueness
            if dialect == "sqlite":
                assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
                assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
            else:
                assert "debt_repayment" in next(t["labels"] for t in inspect(conn).get_enums() if t["name"] == "wallet_transaction_type")
            conn.execute(update(Debt).where(Debt.id == debt_id).values(status="PARTIALLY_PAID", remaining_amount=9000))
        with pytest.raises(RuntimeError, match="downgrade refused"):
            run_migration(engine, REPAYMENT_MIGRATION.downgrade)
        with engine.begin() as conn:
            row = conn.execute(select(Debt.__table__)).one()
            assert row.remaining_amount == 9000 and row.written_off_at is not None
            movement_id = uuid4()
            conn.execute(insert(WalletTransaction).values(
                id=movement_id, wallet_id=ids["wallet"], user_id=ids["user"],
                transaction_code=uuid4().hex, transaction_type="debt_repayment",
                direction="debit", status="completed", amount=Decimal(1000),
                balance_before=Decimal(49000), balance_after=Decimal(48000),
            ))
            repayment(conn, ids, debt_id, wallet_transaction_id=movement_id)
            # WRITTEN_OFF itself fits the old CHECK; the ledger/allocation guard
            # independently prevents a downgrade that loses type compatibility.
            conn.execute(update(Debt).where(Debt.id == debt_id).values(status="WRITTEN_OFF"))
        with pytest.raises(RuntimeError, match="downgrade refused"):
            run_migration(engine, REPAYMENT_MIGRATION.downgrade)
        with engine.connect() as conn:
            assert conn.execute(select(WalletTransaction.id).where(WalletTransaction.id == ids["transaction"])).one()
            assert conn.execute(select(WalletTransaction.id).where(WalletTransaction.id == movement_id)).one()
            assert conn.execute(text("SELECT count(*) FROM debt_repayments")).scalar() == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("dialect", ["sqlite", "postgresql"])
@pytest.mark.parametrize("operation", ["upgrade", "downgrade"])
def test_offline_repayment_migration_refuses_unvalidated_changes(dialect, operation):
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True})
    with Operations.context(context), pytest.raises(RuntimeError, match="online validation"):
        getattr(REPAYMENT_MIGRATION, operation)()
