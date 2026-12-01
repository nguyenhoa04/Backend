"""Inactive foundation: identical constraints in ORM and migrated databases."""
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
import importlib.util
import logging
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.autogenerate import compare_metadata
from pydantic import ValidationError
import pytest
from sqlalchemy import CheckConstraint, Enum, MetaData, create_engine, event, inspect, insert, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, StatementError

from app.core.config import Settings, settings
from app.db.base import Base
from app.models.debt import Debt, DebtStatus
from app.models.debt_reminder_event import DebtReminderEvent
from app.models.debt_repayment import DebtRepayment
from app.models.terms_acceptance import TermsAcceptance


BACKEND = Path(__file__).parents[1]
NEW_TABLES = {"debts", "debt_repayments", "debt_reminder_events", "terms_acceptances"}
OLD_TABLES = [t for t in Base.metadata.sorted_tables if t.name not in NEW_TABLES | {"terms_documents", "terms_policy_state", "terms_consent_evidence", "account_documents", "account_policy", "account_consent_events", "academic_demo_environment", "academic_demo_acknowledgements", "session_resets", "payos_payments", "payos_topups"}]
SPEC = importlib.util.spec_from_file_location("debt_migration", BACKEND / "migrations/versions/20261016_0016_debt_foundation.py")
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)
REPAYMENT_SPEC = importlib.util.spec_from_file_location("repayment_migration", BACKEND / "migrations/versions/20261016_0017_debt_repayment.py")
REPAYMENT_MIGRATION = importlib.util.module_from_spec(REPAYMENT_SPEC)
REPAYMENT_SPEC.loader.exec_module(REPAYMENT_MIGRATION)
NOW = datetime.now(timezone.utc)


def schema_engine(url):
    engine = create_engine(url)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(dbapi, _):
            dbapi.execute("PRAGMA foreign_keys=ON")
    return engine


def seed_history(conn):
    ids = {name: uuid4() for name in ("user", "cabinet", "session", "order", "wallet", "transaction")}
    values = {
        "users": dict(id=ids["user"], email="schema@example.com", full_name="Schema Test", password_hash="test"),
        "cabinets": dict(id=ids["cabinet"], cabinet_code="SCHEMA", name="Schema Cabinet"),
        "shopping_sessions": dict(id=ids["session"], session_code="SCHEMA", user_id=ids["user"], cabinet_id=ids["cabinet"], status="pending_checkout"),
        "wallets": dict(id=ids["wallet"], user_id=ids["user"], balance=Decimal("49000.00")),
        "orders": dict(id=ids["order"], order_code="SCHEMA", user_id=ids["user"], session_id=ids["session"], final_amount=Decimal("60000.00"), status="confirmed"),
        "wallet_transactions": dict(id=ids["transaction"], wallet_id=ids["wallet"], user_id=ids["user"], transaction_code="SCHEMA", transaction_type="debit", direction="debit", status="completed", amount=Decimal("1000.00"), balance_before=Decimal("50000.00"), balance_after=Decimal("49000.00")),
    }
    for name, row in values.items():
        conn.execute(insert(Base.metadata.tables[name]).values(**row))
    return ids


def debt(conn, ids, **overrides):
    row = dict(id=uuid4(), user_id=ids["user"], order_id=ids["order"], session_id=ids["session"], original_amount=10000, remaining_amount=10000)
    row.update(overrides)
    conn.execute(insert(Debt).values(**row))
    return row["id"]


def repayment(conn, ids, debt_id, **overrides):
    row = dict(id=uuid4(), debt_id=debt_id, wallet_transaction_id=ids["transaction"], amount=1000, idempotency_key=uuid4().hex)
    row.update(overrides)
    conn.execute(insert(DebtRepayment).values(**row))


def reminder(conn, debt_id, **overrides):
    row = dict(id=uuid4(), debt_id=debt_id, reminder_key="policy-v1/day-7", channel="email", idempotency_key=uuid4().hex, scheduled_for=NOW)
    row.update(overrides)
    conn.execute(insert(DebtReminderEvent).values(**row))


def acceptance(conn, ids, **overrides):
    row = dict(id=uuid4(), user_id=ids["user"], terms_version="demo-v1", acceptance_source="customer_app", ip_address="127.0.0.1", user_agent="schema test", request_id="request-1", document_sha256="a" * 64)
    row.update(overrides)
    conn.execute(insert(TermsAcceptance).values(**row))


def snapshot(conn):
    return {t.name: list(conn.execute(select(t).order_by(*t.primary_key.columns))) for t in OLD_TABLES}


@pytest.fixture(params=["metadata", "migration"])
def foundation(request, tmp_path):
    engine = schema_engine(f"sqlite:///{tmp_path / 'foundation.db'}")
    try:
        if request.param == "metadata":
            Base.metadata.create_all(engine)
        else:
            Base.metadata.create_all(engine, tables=OLD_TABLES)
            with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
                MIGRATION.upgrade()
                REPAYMENT_MIGRATION.upgrade()
        with engine.begin() as conn:
            yield conn, seed_history(conn)
    finally:
        engine.dispose()


@pytest.mark.parametrize("status,remaining,written_off", [
    (DebtStatus.OPEN, 10000, None),
    (DebtStatus.PARTIALLY_PAID, 5000, None),
    (DebtStatus.PAID, 0, None),
    (DebtStatus.WRITTEN_OFF, 10000, NOW),
    (DebtStatus.PARTIALLY_PAID, 5000, NOW),
    (DebtStatus.PAID, 0, NOW),
])
def test_debt_status_and_integer_roundtrip_do_not_move_wallet_money(foundation, status, remaining, written_off):
    conn, ids = foundation
    before = snapshot(conn)
    debt(conn, ids, status=status, remaining_amount=remaining, written_off_at=written_off, due_at=NOW, write_off_at=NOW)
    acceptance(conn, ids)
    row = conn.execute(select(Debt.__table__)).one()
    assert type(row.original_amount) is int and type(row.remaining_amount) is int
    assert row.status == status and row.created_at and row.updated_at and row.due_at and row.write_off_at
    assert snapshot(conn) == before
    terms = conn.execute(select(TermsAcceptance.__table__)).one()
    assert terms.accepted_at and terms.request_id == "request-1" and terms.document_sha256 == "a" * 64


@pytest.mark.parametrize("overrides", [
    {"original_amount": -1}, {"original_amount": 0}, {"remaining_amount": -1},
    {"remaining_amount": 10001}, {"status": "INVALID"}, {"currency": "USD"},
    {"remaining_amount": 5000}, {"status": "PAID"},
    {"status": "PARTIALLY_PAID"}, {"status": "PARTIALLY_PAID", "remaining_amount": 0},
    {"status": "WRITTEN_OFF"},
])
def test_database_rejects_invalid_debt_states(foundation, overrides):
    conn, ids = foundation
    with pytest.raises(IntegrityError), conn.begin_nested():
        debt(conn, ids, **overrides)


@pytest.mark.parametrize("column", ["user_id", "order_id", "session_id"])
def test_debt_references_must_exist(foundation, column):
    conn, ids = foundation
    with pytest.raises(IntegrityError), conn.begin_nested():
        debt(conn, ids, **{column: uuid4()})


def test_one_debt_per_order_and_restrict_parent_deletion(foundation):
    conn, ids = foundation
    debt(conn, ids)
    with pytest.raises(IntegrityError), conn.begin_nested():
        debt(conn, ids)
    for name, identity in (("users", ids["user"]), ("orders", ids["order"]), ("shopping_sessions", ids["session"])):
        table = Base.metadata.tables[name]
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(table.delete().where(table.c.id == identity))


@pytest.mark.parametrize("amount", [1.5, 10000.0, Decimal("10000"), True, "10000", 2**63])
def test_python_amounts_cannot_be_silently_truncated(foundation, amount):
    conn, ids = foundation
    with pytest.raises(StatementError, match="64-bit integers"), conn.begin_nested():
        debt(conn, ids, original_amount=amount)


def test_sqlite_fractional_raw_sql_is_rejected(foundation):
    conn, ids = foundation
    debt_id = debt(conn, ids)
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(text("UPDATE debts SET original_amount=10000.5, remaining_amount=10000.5"))
    repayment(conn, ids, debt_id)
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(text("UPDATE debt_repayments SET amount=0.5"))
    assert conn.execute(text("SELECT typeof(original_amount), typeof(remaining_amount) FROM debts")).one() == ("integer", "integer")


@pytest.mark.parametrize("overrides", [{"amount": 0}, {"amount": -1}, {"debt_id": uuid4()}, {"wallet_transaction_id": uuid4()}, {"idempotency_key": " "}])
def test_repayment_amounts_identity_and_ledger_references(foundation, overrides):
    conn, ids = foundation
    debt_id = debt(conn, ids)
    row = {"debt_id": debt_id, **overrides}
    with pytest.raises(IntegrityError), conn.begin_nested():
        repayment(conn, ids, **row)


def test_allocations_are_idempotent_and_allow_multiple_debts_per_ledger_entry(foundation):
    conn, ids = foundation
    first = debt(conn, ids)
    repayment(conn, ids, first, amount=500, idempotency_key="allocation-1")
    with pytest.raises(IntegrityError), conn.begin_nested():
        repayment(conn, ids, first, idempotency_key="different-key-same-allocation")
    other_order = uuid4()
    conn.execute(insert(Base.metadata.tables["orders"]).values(id=other_order, order_code="OTHER", user_id=ids["user"]))
    second = debt(conn, ids, order_id=other_order, session_id=None)
    with pytest.raises(IntegrityError), conn.begin_nested():
        repayment(conn, ids, second, idempotency_key="allocation-1")
    repayment(conn, ids, second, amount=500, idempotency_key="allocation-2")
    assert list(conn.execute(select(DebtRepayment.__table__.c.amount)).scalars()) == [500, 500]
    assert conn.execute(select(Base.metadata.tables["wallet_transactions"].c.id)).all() == [(ids["transaction"],)]
    for table, identity in ((Debt.__table__, first), (Base.metadata.tables["wallet_transactions"], ids["transaction"])):
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(table.delete().where(table.c.id == identity))


@pytest.mark.parametrize("overrides", [
    {"idempotency_key": "reminder-1", "reminder_key": "policy-v1/day-14"}, {}, {"debt_id": uuid4()},
    {"reminder_key": " "}, {"channel": " "}, {"idempotency_key": " "}, {"scheduled_for": None},
])
def test_reminder_reservations_deduplicate_and_validate(foundation, overrides):
    conn, ids = foundation
    debt_id = debt(conn, ids)
    reminder(conn, debt_id, idempotency_key="reminder-1")
    row = {"debt_id": debt_id, **overrides}
    with pytest.raises(IntegrityError), conn.begin_nested():
        reminder(conn, **row)


def test_reminder_channels_and_occurrences_are_separate(foundation):
    conn, ids = foundation
    debt_id = debt(conn, ids)
    reminder(conn, debt_id)
    reminder(conn, debt_id, channel="push")
    reminder(conn, debt_id, reminder_key="policy-v1/day-14")
    assert len(conn.execute(select(DebtReminderEvent.__table__)).all()) == 3
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(Debt.__table__.delete().where(Debt.id == debt_id))


@pytest.mark.parametrize("overrides", [{}, {"user_id": uuid4()}, {"terms_version": " "}, {"acceptance_source": ""}, {"document_sha256": "bad"}])
def test_terms_acceptance_audit_and_unique_version(foundation, overrides):
    conn, ids = foundation
    acceptance(conn, ids)
    with pytest.raises(IntegrityError), conn.begin_nested():
        acceptance(conn, ids, **overrides)
    acceptance(conn, ids, terms_version="demo-v2")
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(Base.metadata.tables["users"].delete().where(Base.metadata.tables["users"].c.id == ids["user"]))


def test_metadata_and_migration_have_matching_tables_constraints_indexes_and_defaults(foundation):
    conn, _ = foundation
    assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True, "include_object": lambda obj, name, kind, reflected, compare_to: name not in {"terms_documents", "terms_policy_state", "terms_consent_evidence", "uq_terms_v1_one_approved", "ix_terms_v1_consent_user_time", "account_documents", "account_policy", "account_consent_events", "ix_account_consent_user_sequence", "academic_demo_environment", "academic_demo_acknowledgements", "session_resets", "ix_session_resets_cabinet_id", "payos_payments", "ix_payos_payments_order_id", "ix_payos_payments_payos_order_code", "ix_payos_payments_payment_link_id", "uq_payos_unresolved_order", "payos_topups", "ix_payos_topups_user_id", "ix_payos_topups_wallet_id", "ix_payos_topups_payos_order_code", "uq_payos_topup_open_wallet"}}), Base.metadata) == []
    for name in NEW_TABLES:
        assert name in inspect(conn).get_table_names()
        assert {item["name"] for item in inspect(conn).get_check_constraints(name)} == {
            item.name for item in Base.metadata.tables[name].constraints if isinstance(item, CheckConstraint)
        }


def alembic_config():
    # No logging INI: migrations must not disable the suite's existing loggers
    # or replace pytest's capture handlers through env.py/fileConfig.
    config = Config()
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    return config


def migration_roundtrip(url, monkeypatch, *, preceding_schema_fixture=False):
    engine = schema_engine(url)
    handlers = list(logging.getLogger().handlers)
    logger_states = {name: logger.disabled for name, logger in logging.Logger.manager.loggerDict.items() if isinstance(logger, logging.Logger)}
    try:
        assert not inspect(engine).get_table_names(), "Use an empty disposable test database only"
        monkeypatch.setattr(settings, "DATABASE_URL", url)
        config = alembic_config()
        if preceding_schema_fixture:
            # Isolate the new delta on PostgreSQL: the existing initial migration
            # double-creates native enums on an empty database. Do not alter it
            # as part of the inactive debt foundation.
            legacy = MetaData()
            for table in OLD_TABLES:
                table.to_metadata(legacy)
            legacy.tables["wallet_transactions"].c.transaction_type.type = Enum(
                "topup", "debit", "purchase", "refund", "adjustment", name="wallet_transaction_type",
            )
            # to_metadata also copies the original Enum's creation hook. Create
            # the actual old native type first so checkfirst cannot introduce
            # the new label before the migration being tested.
            legacy.tables["wallet_transactions"].c.transaction_type.type.create(engine, checkfirst=True)
            legacy.tables["orders"].c.payment_status.type = Enum(
                "unpaid", "paid", "failed", "refunded", name="order_payment_status",
            )
            legacy.tables["orders"].c.payment_status.type.create(engine, checkfirst=True)
            legacy.create_all(engine)
            command.stamp(config, "20261008_0015")
        else:
            command.upgrade(config, "20261008_0015")
        with engine.begin() as conn:
            ids = seed_history(conn)
            before = snapshot(conn)
            ledger_schema = inspect(conn).get_unique_constraints("wallet_transactions")
        command.upgrade(config, "head")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "20261201_0024"
            assert snapshot(conn) == before
            assert inspect(conn).get_unique_constraints("wallet_transactions") == ledger_schema
            assert all(conn.execute(text(f"SELECT count(*) FROM {name}")).scalar_one() == 0 for name in NEW_TABLES)
            # Actual migrated constraints, not only metadata-generated DDL.
            for overrides in ({"remaining_amount": -1}, {"original_amount": 0}, {"status": "PAID"}, {"user_id": uuid4()}):
                with pytest.raises(IntegrityError), conn.begin_nested():
                    debt(conn, ids, **overrides)
            first = debt(conn, ids)
            with pytest.raises(IntegrityError), conn.begin_nested():
                debt(conn, ids)
            repayment(conn, ids, first)
            with pytest.raises(IntegrityError), conn.begin_nested():
                repayment(conn, ids, first)
            reminder(conn, first)
            with pytest.raises(IntegrityError), conn.begin_nested():
                reminder(conn, first)
            acceptance(conn, ids)
            with pytest.raises(IntegrityError), conn.begin_nested():
                acceptance(conn, ids)
        with pytest.raises(RuntimeError, match="contains data"):
            command.downgrade(config, "20261008_0015")
        with engine.begin() as conn:
            assert NEW_TABLES <= set(inspect(conn).get_table_names())
            assert snapshot(conn) == before
            for name in ("debt_repayments", "debt_reminder_events", "terms_acceptances", "debts"):
                conn.execute(Base.metadata.tables[name].delete())  # Disposable fixtures only.
        command.downgrade(config, "20261008_0015")
        with engine.connect() as conn:
            assert not (NEW_TABLES & set(inspect(conn).get_table_names()))
            assert snapshot(conn) == before
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "20261008_0015"
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert snapshot(conn) == before
    finally:
        engine.dispose()
        assert logging.getLogger().handlers == handlers
        assert all(logging.getLogger(name).disabled == disabled for name, disabled in logger_states.items())


def test_full_sqlite_upgrade_downgrade_preserves_populated_history(tmp_path, monkeypatch):
    migration_roundtrip(f"sqlite:///{tmp_path / 'roundtrip.db'}", monkeypatch)


def test_postgresql_0015_fixture_upgrade_downgrade_preserves_populated_history(monkeypatch):
    url = os.environ.get("DEBT_SCHEMA_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires an explicitly supplied empty disposable PostgreSQL database")
    parsed = make_url(url)
    assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("debt_schema_test_")
    migration_roundtrip(url, monkeypatch, preceding_schema_fixture=True)


def test_new_migration_compiles_postgresql_ddl_without_altering_existing_tables():
    output = StringIO()
    context = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        MIGRATION.upgrade()
    sql = output.getvalue()
    for name in NEW_TABLES:
        assert f"CREATE TABLE {name}" in sql
    assert "BIGINT" in sql and "RESTRICT" in sql
    assert "ALTER TABLE" not in sql and "ALTER TYPE" not in sql and "INSERT INTO" not in sql


def test_debt_settings_are_disabled_and_demo_intervals_are_configurable(monkeypatch):
    for key in ("DEBT_SETTLEMENT_ENABLED", "DEBT_WRITE_OFF_DAYS", "DEBT_REMINDER_DAYS", "MIN_WALLET_BALANCE_TO_UNLOCK"):
        monkeypatch.delenv(key, raising=False)
    defaults = Settings(_env_file=None)
    assert defaults.DEBT_SETTLEMENT_ENABLED is False
    assert defaults.DEBT_WRITE_OFF_DAYS == 30 and defaults.DEBT_REMINDER_DAYS == [1, 3, 7]
    assert defaults.MIN_WALLET_BALANCE_TO_UNLOCK == 50000
    monkeypatch.setenv("DEBT_WRITE_OFF_DAYS", "90")
    monkeypatch.setenv("DEBT_REMINDER_DAYS", "[2,5,10]")
    monkeypatch.setenv("MIN_WALLET_BALANCE_TO_UNLOCK", "70000")
    configured = Settings(_env_file=None)
    assert configured.DEBT_WRITE_OFF_DAYS == 90 and configured.DEBT_REMINDER_DAYS == [2, 5, 10]
    assert configured.MIN_WALLET_BALANCE_TO_UNLOCK == 70000
    for field in ("DEBT_WRITE_OFF_DAYS", "DEBT_REMINDER_DAYS"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{field: 0})


@pytest.mark.parametrize("days", [[], [0], [-1], [1, 0, 7], [1.5], [True], ["3"]])
def test_reminder_offsets_require_positive_integer_days(days):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DEBT_REMINDER_DAYS=days)


def test_reminder_default_lists_are_independent(monkeypatch):
    monkeypatch.delenv("DEBT_REMINDER_DAYS", raising=False)
    first = Settings(_env_file=None)
    first.DEBT_REMINDER_DAYS.append(14)
    assert Settings(_env_file=None).DEBT_REMINDER_DAYS == [1, 3, 7]
