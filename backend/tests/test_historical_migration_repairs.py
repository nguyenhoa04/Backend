"""Exercise the real historical chain, exclusively in disposable databases."""
from collections import Counter
from decimal import Decimal
import os
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import MetaData, create_engine, event, inspect, insert, select, text
from sqlalchemy.engine import Engine, make_url

from app.core.config import settings
from test_debt_foundation import schema_engine


HEAD = "20261201_0023"
INITIAL = "20260322_0001"
BACKEND = Path(__file__).parents[1]


@pytest.fixture(params=["sqlite", "postgresql"])
def migrated_database(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'historical-chain.db'}"
    else:
        supplied = os.environ.get("DEBT_SCHEMA_TEST_POSTGRES_URL")
        if not supplied:
            pytest.skip("Requires an explicitly supplied disposable PostgreSQL database")
        parsed = make_url(supplied)
        assert parsed.get_backend_name() == "postgresql"
        assert parsed.database.startswith("debt_schema_test_")
        # Each test creates a new database; never drop/reuse a supplied store.
        name = f"debt_schema_test_history_{uuid4().hex}"
        admin = create_engine(parsed, isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as conn:
                conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
        finally:
            admin.dispose()
        url = parsed.set(database=name).render_as_string(hide_password=False)
    engine = schema_engine(url)
    assert inspect(engine).get_table_names() == []
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config()  # Do not reconfigure the test process's logging.
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    try:
        yield engine, config
    finally:
        engine.dispose()


def upgrade(database, revision):
    command.upgrade(database[1], revision)


def downgrade(database, revision):
    command.downgrade(database[1], revision)


def rows(engine, name, columns):
    with engine.connect() as conn:
        table = MetaData()
        table.reflect(bind=conn, only=[name])
        target = table.tables[name]
        return sorted([tuple(row) for row in conn.execute(select(*(target.c[c] for c in columns)))], key=str)


def seed_initial(database):
    upgrade(database, INITIAL)
    engine, _ = database
    ids = {key: uuid4() for key in ("user", "cabinet", "wallet", "session", "order", "item")}
    metadata = MetaData()
    metadata.reflect(engine)
    payloads = {
        "users": {"id": ids["user"], "email": "history@example.com", "full_name": "Historical User", "password_hash": "fixture-only"},
        "cabinets": {"id": ids["cabinet"], "cabinet_code": "HISTORY", "name": "Historical Cabinet"},
        "wallets": {"id": ids["wallet"], "user_id": ids["user"], "balance": Decimal("52000")},
        "shopping_sessions": {"id": ids["session"], "session_code": "HISTORY", "user_id": ids["user"], "cabinet_id": ids["cabinet"]},
        "orders": {"id": ids["order"], "order_code": "HISTORY", "user_id": ids["user"], "wallet_id": ids["wallet"], "session_id": ids["session"], "status": "confirmed", "payment_status": "paid", "subtotal_amount": Decimal("10000"), "final_amount": Decimal("10000")},
        "order_items": {"id": ids["item"], "order_id": ids["order"], "sku_snapshot": "history-snack", "product_name_snapshot": "Historical Snack", "unit_price": Decimal("10000"), "quantity": 1, "line_total": Decimal("10000")},
    }
    with engine.begin() as conn:
        for name, payload in payloads.items():
            conn.execute(insert(metadata.tables[name]).values(**db_values(engine, payload)))
        for kind, amount, before, after in (
            ("topup", 60000, 0, 60000), ("debit", 10000, 60000, 50000),
            ("refund", 1000, 50000, 51000), ("adjustment", 1000, 51000, 52000),
        ):
            conn.execute(insert(metadata.tables["wallet_transactions"]).values(**db_values(engine, dict(
                id=uuid4(), wallet_id=ids["wallet"],
                order_id=ids["order"] if kind == "debit" else None,
                transaction_code=f"HISTORY-{kind}", transaction_type=kind, status="completed",
                amount=Decimal(amount), balance_before=Decimal(before), balance_after=Decimal(after),
                description="Immutable fixture ledger", metadata_json={"source": "historical-fixture"},
            ))))
    return ids


def db_values(engine, payload):
    # SQLite reflection sees CHAR(32), so it has no UUID bind processor.
    return {key: value.hex if isinstance(value, UUID) and engine.dialect.name == "sqlite" else value
            for key, value in payload.items()}


IMMUTABLE_COLUMNS = {
    "users": ["id", "email", "full_name", "password_hash", "created_at"],
    "wallets": ["id", "user_id", "balance", "currency", "is_active", "created_at"],
    "orders": ["id", "order_code", "user_id", "session_id", "subtotal_amount", "final_amount", "payment_status", "created_at"],
    "order_items": ["id", "order_id", "sku_snapshot", "product_name_snapshot", "unit_price", "quantity", "line_total", "created_at"],
    "wallet_transactions": ["id", "wallet_id", "order_id", "transaction_code", "transaction_type", "status", "amount", "balance_before", "balance_after", "description", "metadata_json", "created_at"],
}


def history(engine):
    return {name: rows(engine, name, columns) for name, columns in IMMUTABLE_COLUMNS.items()}


def assert_wallet_fks(engine):
    fks = inspect(engine).get_foreign_keys("wallet_transactions")
    for column, target, action in (("user_id", "users", "CASCADE"), ("session_id", "shopping_sessions", "SET NULL")):
        matching = [fk for fk in fks if fk["constrained_columns"] == [column]]
        assert len(matching) == 1
        assert matching[0]["referred_table"] == target
        assert matching[0]["referred_columns"] == ["id"]
        assert matching[0]["options"]["ondelete"].upper() == action


def test_fresh_full_chain_creates_each_native_enum_once_and_replays(migrated_database):
    engine, _ = migrated_database
    created = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if conn.engine.url.database == engine.url.database and statement.startswith("CREATE TYPE "):
            created.append(statement.split()[2])

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        upgrade(migrated_database, "head")
        upgrade(migrated_database, "head")
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
    assert_wallet_fks(engine)
    if engine.dialect.name == "postgresql":
        assert created and all(count == 1 for count in Counter(created).values())
        assert {name.strip('"') for name in created} == {item["name"] for item in inspect(engine).get_enums()}
        for name in ("cabinet_status", "registration_qr_token_status", "idempotency_key_status"):
            assert created.count(name) == 1
    else:
        assert created == []


def test_empty_initial_revision_downgrade_and_reupgrade(migrated_database):
    engine, _ = migrated_database
    upgrade(migrated_database, INITIAL)
    downgrade(migrated_database, "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    if engine.dialect.name == "postgresql":
        assert inspect(engine).get_enums() == []
    upgrade(migrated_database, "head")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == HEAD


@pytest.mark.parametrize("before,target,type_name,labels", [
    ("20260322_0002", "20260414_0003", "registration_qr_token_status", "'active', 'revoked', 'expired'"),
    ("20260511_0005", "20260511_0006", "idempotency_key_status", "'processing', 'completed'"),
])
def test_explicit_enum_creation_reuses_existing_type_and_roundtrips(
    migrated_database, before, target, type_name, labels,
):
    engine, _ = migrated_database
    seed_initial(migrated_database)
    upgrade(migrated_database, before)
    original = history(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            # Correct existing orphan type, as after a prior interrupted setup.
            conn.exec_driver_sql(f"CREATE TYPE {type_name} AS ENUM ({labels})")
    upgrade(migrated_database, target)
    assert history(engine) == original
    downgrade(migrated_database, before)
    assert history(engine) == original
    upgrade(migrated_database, target)
    assert history(engine) == original


@pytest.mark.parametrize("checkpoint", [
    INITIAL, "20260322_0002", "20260414_0004", "20260511_0005",
    "20260511_0006", "20260605_0010", "20261008_0015",
    "20261016_0016", "20261016_0017", "20261017_0019", HEAD,
])
def test_populated_real_checkpoint_to_head_preserves_history(migrated_database, checkpoint):
    engine, _ = migrated_database
    ids = seed_initial(migrated_database)
    before = history(engine)
    upgrade(migrated_database, checkpoint)
    # No stamping or metadata bootstrap: every historical revision is executed.
    upgrade(migrated_database, "head")
    upgrade(migrated_database, "head")
    assert history(engine) == before
    assert rows(engine, "users", ["role"]) == [("user",)]
    assert_wallet_fks(engine)
    with engine.connect() as conn:
        ledger = conn.execute(text("SELECT transaction_type, direction, user_id, session_id FROM wallet_transactions")).mappings().all()
        for entry in ledger:
            assert str(entry["user_id"]).replace("-", "") == ids["user"].hex
            assert entry["direction"] == ("debit" if entry["transaction_type"] == "debit" else "credit")
            assert (entry["session_id"] is not None) == (entry["transaction_type"] == "debit")
        assert conn.scalar(text("SELECT count(*) FROM debts")) == 0


@pytest.mark.parametrize("duplicate", [False, True])
def test_populated_0013_to_0014_preserves_events_or_refuses_duplicates(migrated_database, duplicate):
    engine, _ = migrated_database
    ids = seed_initial(migrated_database)
    upgrade(migrated_database, "20260928_0013")
    metadata = MetaData()
    metadata.reflect(engine, only=["device_events", "session_carts"])
    with engine.begin() as conn:
        for index, kind in enumerate(("product_interaction", "product_interaction", "door_closed")):
            identity = "interaction-0" if duplicate else f"interaction-{index}"
            conn.execute(insert(metadata.tables["device_events"]).values(**db_values(engine, dict(
                id=uuid4(), cabinet_id=ids["cabinet"], session_id=ids["session"],
                device_type="raspberry_pi", device_code="HISTORY-PI", event_type=kind,
                correlation_id=f"history-{index}",
                payload_json={"event_id": identity, "original_evidence": {"index": index}},
            ))))
        conn.execute(insert(metadata.tables["session_carts"]).values(**db_values(engine, dict(
            id=uuid4(), session_id=ids["session"], snapshot_version="event:history",
        ))))
    before = history(engine)
    event_columns = ["id", "event_type", "payload_json", "correlation_id", "created_at"]
    events_before = rows(engine, "device_events", event_columns)
    cart_columns = ["id", "session_id", "snapshot_version", "status", "source", "total_quantity", "subtotal", "created_at"]
    cart_before = rows(engine, "session_carts", cart_columns)
    if duplicate:
        with pytest.raises(RuntimeError, match="Review duplicate/invalid historical product event_id"):
            upgrade(migrated_database, "20261006_0014")
        assert "event_id" not in {column["name"] for column in inspect(engine).get_columns("device_events")}
        assert "cart_version" not in {column["name"] for column in inspect(engine).get_columns("session_carts")}
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "20260928_0013"
    else:
        upgrade(migrated_database, "20261006_0014")
        assert dict(rows(engine, "device_events", ["correlation_id", "event_id"])) == {
            "history-0": "interaction-0", "history-1": "interaction-1", "history-2": None,
        }
        assert rows(engine, "session_carts", ["cart_version"]) == [(1,)]
        upgrade(migrated_database, "head")
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
    assert history(engine) == before
    assert rows(engine, "device_events", event_columns) == events_before
    assert rows(engine, "session_carts", cart_columns) == cart_before


def test_role_roundtrip_retains_enum_identity_and_rejects_operator_loss(migrated_database):
    engine, _ = migrated_database
    seed_initial(migrated_database)
    upgrade(migrated_database, "20260414_0004")
    before = history(engine)
    oid = None
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            oid = conn.scalar(text("SELECT oid FROM pg_type WHERE typname='user_role'"))
    upgrade(migrated_database, "20260511_0005")
    assert rows(engine, "users", ["role"]) == [("user",)]
    downgrade(migrated_database, "20260414_0004")
    assert rows(engine, "users", ["role"]) == [("customer",)]
    assert history(engine) == before
    if oid:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT oid FROM pg_type WHERE typname='user_role'")) == oid
    upgrade(migrated_database, "20260511_0005")
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET role='operator'"))
    operator_history = history(engine)
    with pytest.raises(RuntimeError, match="Operator users.*downgrade refused"):
        downgrade(migrated_database, "20260414_0004")
    assert history(engine) == operator_history
    assert rows(engine, "users", ["role"]) == [("operator",)]
    assert "refresh_tokens" in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "20260511_0005"


def test_ledger_backfill_roundtrip_preserves_original_transactions(migrated_database):
    engine, _ = migrated_database
    seed_initial(migrated_database)
    upgrade(migrated_database, "20260511_0006")
    before = history(engine)
    upgrade(migrated_database, "20260512_0007")
    assert_wallet_fks(engine)
    assert history(engine) == before
    downgrade(migrated_database, "20260511_0006")
    assert history(engine) == before
    upgrade(migrated_database, "20260512_0007")
    assert history(engine) == before
    assert_wallet_fks(engine)


@pytest.mark.parametrize("variant", ["present", "missing", "renamed", "conflicting"])
def test_catalog_fks_reuse_repair_or_refuse_and_survive_downgrade(migrated_database, variant):
    engine, _ = migrated_database
    ids = seed_initial(migrated_database)
    upgrade(migrated_database, "20260605_0010")
    with engine.begin() as conn:
        table = MetaData()
        table.reflect(conn, only=["cabinet_inventory"])
        conn.execute(insert(table.tables["cabinet_inventory"]).values(**db_values(engine, dict(
            id=uuid4(), cabinet_id=ids["cabinet"], sku="history-snack",
            product_name="Historical Snack", unit_price=Decimal("10000"), quantity=3, unit_weight_grams=54,
        ))))
        if variant != "present":
            with Operations.context(MigrationContext.configure(conn)) as operations:
                with operations.batch_alter_table("wallet_transactions") as batch:
                    batch.drop_constraint("fk_wallet_transactions_user_id_users", type_="foreignkey")
                    if variant != "missing":
                        batch.create_foreign_key(
                            "legacy_wallet_user_fk" if variant == "renamed" else "fk_wallet_transactions_user_id_users",
                            "users", ["user_id"], ["id"],
                            ondelete="CASCADE" if variant == "renamed" else "RESTRICT",
                        )
    before = history(engine)
    inventory_before = rows(engine, "cabinet_inventory", ["id", "cabinet_id", "sku", "quantity", "unit_price"])
    if variant == "conflicting":
        with pytest.raises(RuntimeError, match="Conflicting wallet foreign key"):
            upgrade(migrated_database, "20260914_0011")
        assert "products" not in inspect(engine).get_table_names()
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "20260605_0010"
    else:
        upgrade(migrated_database, "20260914_0011")
        assert_wallet_fks(engine)
        downgrade(migrated_database, "20260605_0010")
        assert_wallet_fks(engine)
        upgrade(migrated_database, "20260914_0011")
        assert_wallet_fks(engine)
    assert history(engine) == before
    assert rows(engine, "cabinet_inventory", ["id", "cabinet_id", "sku", "quantity", "unit_price"]) == inventory_before
