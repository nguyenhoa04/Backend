"""Exercise the new Alembic head on explicitly disposable databases only."""
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import MetaData, inspect, insert

import pytest

from app.models.payos_payment import PayosPayment
from test_historical_migration_repairs import (
    migrated_database, seed_initial, upgrade, downgrade, rows,
)


def test_payos_revision_is_the_only_head_and_follows_session_resets():
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["20261201_0024"]
    assert script.get_revision("20261201_0024").down_revision == "20261201_0023"
    assert script.get_revision("20261201_0023").down_revision == "20261029_0022"


def test_payos_upgrade_preserves_ledger_and_blocks_history_deletion(migrated_database):
    database = migrated_database
    engine, _ = database
    ids = seed_initial(database)
    upgrade(database, "20261029_0022")
    before = rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"])
    upgrade(database, "head")
    upgrade(database, "head")
    inspector = inspect(engine)
    assert {col["name"] for col in inspector.get_columns("payos_payments")} == set(PayosPayment.__table__.columns.keys())
    assert any(index["name"] == "uq_payos_unresolved_order" and index["unique"]
        for index in inspector.get_indexes("payos_payments"))
    assert inspector.get_foreign_keys("payos_payments")[0]["referred_table"] == "orders"
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn, opts={
            "compare_type": True, "compare_server_default": True,
            "include_object": lambda obj, name, kind, reflected, compare_to:
                name.startswith(("payos_", "ix_payos_", "uq_payos_", "ck_payos_"))
                if kind in {"table", "index", "unique_constraint"} else True,
        }), PayosPayment.metadata) == []
    assert rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"]) == before
    downgrade(database, "20261029_0022")
    upgrade(database, "head")
    metadata = MetaData()
    metadata.reflect(engine, only=["payos_payments"])
    with engine.begin() as conn:
        conn.execute(insert(PayosPayment).values(id=uuid4(), order_id=ids["order"],
            payos_order_code=123, amount=10000, description="TEST", status="PENDING",
            checkout_url="http://127.0.0.1/test", qr_code="TEST"))
    with pytest.raises(RuntimeError, match="payment history"):
        downgrade(database, "20261029_0022")
    assert rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"]) == before
    assert "payos_payments" in inspect(engine).get_table_names()
