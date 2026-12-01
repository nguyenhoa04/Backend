from datetime import datetime, timezone

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, insert
import pytest

from app.db.base import Base
from app.models.payos_topup import PayosTopup
from test_historical_migration_repairs import migrated_database, seed_initial, upgrade, downgrade, rows


def test_funding_migration_preserves_ledger_and_matches_metadata(migrated_database):
    engine, _ = migrated_database
    ids = seed_initial(migrated_database)
    upgrade(migrated_database, "20261201_0023")
    before = rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"])
    upgrade(migrated_database, "head")
    upgrade(migrated_database, "head")
    assert {c["name"] for c in inspect(engine).get_columns("payos_topups")} == set(PayosTopup.__table__.columns.keys())
    with engine.connect() as conn:
        differences = compare_metadata(MigrationContext.configure(conn, opts={
            "compare_type": True, "compare_server_default": True,
            "include_object": lambda obj, name, kind, reflected, other:
                name.startswith(("payos_topup", "ix_payos_topup", "uq_payos_topup", "ck_payos_topup"))
                if kind in {"table", "index", "unique_constraint"} else True,
        }), Base.metadata)
        assert differences == []
    assert rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"]) == before
    downgrade(migrated_database, "20261201_0023")
    upgrade(migrated_database, "head")
    with engine.begin() as conn:
        conn.execute(insert(PayosTopup).values(user_id=ids["user"], wallet_id=ids["wallet"],
            idempotency_key="migration-only", payos_order_code=2147483648, amount=50000,
            description="NMIGRATE", expired_at=datetime.now(timezone.utc)))
    with pytest.raises(RuntimeError, match="funding history"):
        downgrade(migrated_database, "20261201_0023")
    assert "payos_topups" in inspect(engine).get_table_names()
    assert rows(engine, "wallet_transactions", ["id", "amount", "balance_before", "balance_after"]) == before
