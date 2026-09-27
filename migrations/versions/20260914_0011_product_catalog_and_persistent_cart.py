"""add product catalog, cabinet layout, persistent carts, and stock ledger

Revision ID: 20260914_0011
Revises: 20260605_0010
Create Date: 2026-09-14 00:00:00
"""

from datetime import datetime, timezone
from typing import Sequence, Union
from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision: str = "20260914_0011"
down_revision: Union[str, Sequence[str], None] = "20260605_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("ai_class", sa.String(length=100), nullable=True),
        sa.Column("unit", sa.String(length=30), nullable=False, server_default="box"),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_weight_grams", sa.Float(), nullable=False, server_default="0"),
        sa.Column("image_url", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_products_sku", "products", ["sku"], unique=True)
    op.create_index("ix_products_ai_class", "products", ["ai_class"], unique=True)

    op.add_column("cabinet_inventory", sa.Column("product_id", sa.Uuid(), nullable=True))
    op.create_index("ix_cabinet_inventory_product_id", "cabinet_inventory", ["product_id"])

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, sku, product_name, unit_price, unit_weight_grams "
            "FROM cabinet_inventory ORDER BY created_at, id"
        )
    ).mappings()
    product_ids: dict[str, object] = {}
    fruit_skus = {"banana", "orange", "red_apple", "dragon_fruit", "kiwi"}
    now = datetime.now(timezone.utc)
    for row in rows:
        normalized_sku = str(row["sku"]).strip().lower()
        product_id = product_ids.get(normalized_sku)
        if product_id is None:
            product_id = uuid4()
            product_ids[normalized_sku] = product_id
            bind.execute(
                sa.text(
                    "INSERT INTO products "
                    "(id, sku, name, ai_class, unit, unit_price, unit_weight_grams, image_url, is_active, created_at, updated_at) "
                    "VALUES (:id, :sku, :name, :ai_class, :unit, :price, :weight, NULL, :active, :created_at, :updated_at)"
                ),
                {
                    "id": product_id.hex,
                    "sku": normalized_sku,
                    "name": row["product_name"],
                    "ai_class": normalized_sku if normalized_sku in fruit_skus else None,
                    "unit": "box",
                    "price": row["unit_price"],
                    "weight": row["unit_weight_grams"],
                    "active": True,
                    "created_at": now,
                    "updated_at": now,
                },
            )
        bind.execute(
            sa.text("UPDATE cabinet_inventory SET product_id = :product_id WHERE id = :inventory_id"),
            {"product_id": product_id.hex, "inventory_id": row["id"]},
        )

    with op.batch_alter_table("cabinet_inventory") as batch_op:
        batch_op.alter_column("product_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_foreign_key(
            "fk_cabinet_inventory_product_id_products",
            "products",
            ["product_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_unique_constraint(
            "uq_cabinet_inventory_cabinet_product",
            ["cabinet_id", "product_id"],
        )

    # Historical order items remain valid immutable snapshots. Link rows whose
    # SKU exists in the new catalog and clear stale legacy IDs before adding FK.
    bind.execute(
        sa.text(
            "UPDATE order_items SET product_id = "
            "(SELECT products.id FROM products "
            "WHERE products.sku = lower(trim(order_items.sku_snapshot))) "
            "WHERE EXISTS (SELECT 1 FROM products "
            "WHERE products.sku = lower(trim(order_items.sku_snapshot)))"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE order_items SET product_id = NULL "
            "WHERE product_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM products WHERE products.id = order_items.product_id)"
        )
    )
    with op.batch_alter_table("order_items") as batch_op:
        batch_op.create_foreign_key(
            "fk_order_items_product_id_products",
            "products",
            ["product_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_order_items_product_id", "order_items", ["product_id"])

    # Columns were introduced earlier, but their FK constraints were missing.
    with op.batch_alter_table("wallet_transactions") as batch_op:
        batch_op.create_foreign_key(
            "fk_wallet_transactions_user_id_users",
            "users",
            ["user_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_foreign_key(
            "fk_wallet_transactions_session_id_shopping_sessions",
            "shopping_sessions",
            ["session_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "cabinet_shelves",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("shelf_code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cabinet_id", "shelf_code", name="uq_cabinet_shelves_cabinet_code"),
    )
    op.create_index("ix_cabinet_shelves_cabinet_id", "cabinet_shelves", ["cabinet_id"])

    op.create_table(
        "cabinet_slots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("shelf_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("slot_code", sa.String(length=50), nullable=False),
        sa.Column("sensor_channel", sa.String(length=50), nullable=True),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("camera_roi_json", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.CheckConstraint("capacity >= 0", name="ck_cabinet_slots_capacity_non_negative"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["shelf_id"], ["cabinet_shelves.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("shelf_id", "slot_code", name="uq_cabinet_slots_shelf_code"),
    )
    op.create_index("ix_cabinet_slots_shelf_id", "cabinet_slots", ["shelf_id"])
    op.create_index("ix_cabinet_slots_product_id", "cabinet_slots", ["product_id"])

    op.create_table(
        "session_carts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_version", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("source", sa.String(length=50), nullable=False, server_default="pi"),
        sa.Column("total_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        *_timestamps(),
        sa.CheckConstraint("total_quantity >= 0", name="ck_session_carts_total_quantity_non_negative"),
        sa.ForeignKeyConstraint(["session_id"], ["shopping_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_session_carts_session_id", "session_carts", ["session_id"], unique=True)

    op.create_table(
        "session_cart_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("sku_snapshot", sa.String(length=100), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=255), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit_weight_grams", sa.Float(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("quantity > 0", name="ck_session_cart_items_quantity_positive"),
        sa.ForeignKeyConstraint(["cart_id"], ["session_carts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cart_id", "sku_snapshot", name="uq_session_cart_items_cart_sku"),
    )
    op.create_index("ix_session_cart_items_cart_id", "session_cart_items", ["cart_id"])
    op.create_index("ix_session_cart_items_product_id", "session_cart_items", ["product_id"])

    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cabinet_id", sa.Uuid(), nullable=False),
        sa.Column("cabinet_inventory_id", sa.Uuid(), nullable=True),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("refill_log_id", sa.Uuid(), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("movement_type", sa.String(length=30), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("quantity_before", sa.Integer(), nullable=False),
        sa.Column("quantity_after", sa.Integer(), nullable=False),
        sa.Column("reference_code", sa.String(length=100), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["cabinet_id"], ["cabinets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cabinet_inventory_id"], ["cabinet_inventory.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["refill_log_id"], ["cabinet_refill_logs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["session_id"], ["shopping_sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "cabinet_id",
        "cabinet_inventory_id",
        "product_id",
        "session_id",
        "order_id",
        "refill_log_id",
        "actor_user_id",
    ):
        op.create_index(f"ix_inventory_movements_{column}", "inventory_movements", [column])

    inventory_rows = bind.execute(
        sa.text("SELECT id, cabinet_id, product_id, quantity FROM cabinet_inventory")
    ).mappings()
    for row in inventory_rows:
        bind.execute(
            sa.text(
                "INSERT INTO inventory_movements "
                "(id, cabinet_id, cabinet_inventory_id, product_id, movement_type, quantity_delta, "
                "quantity_before, quantity_after, reason, created_at, updated_at) "
                "VALUES (:id, :cabinet_id, :inventory_id, :product_id, 'opening_balance', :delta, "
                "0, :quantity_after, :reason, :created_at, :updated_at)"
            ),
            {
                "id": uuid4().hex,
                "cabinet_id": row["cabinet_id"],
                "inventory_id": row["id"],
                "product_id": row["product_id"],
                "delta": row["quantity"],
                "quantity_after": row["quantity"],
                "reason": "Backfilled from cabinet_inventory during migration 20260914_0011.",
                "created_at": now,
                "updated_at": now,
            },
        )


def downgrade() -> None:
    op.drop_table("inventory_movements")
    op.drop_table("session_cart_items")
    op.drop_table("session_carts")
    op.drop_table("cabinet_slots")
    op.drop_table("cabinet_shelves")
    with op.batch_alter_table("wallet_transactions") as batch_op:
        batch_op.drop_constraint(
            "fk_wallet_transactions_session_id_shopping_sessions", type_="foreignkey"
        )
        batch_op.drop_constraint("fk_wallet_transactions_user_id_users", type_="foreignkey")
    op.drop_index("ix_order_items_product_id", table_name="order_items")
    with op.batch_alter_table("order_items") as batch_op:
        batch_op.drop_constraint("fk_order_items_product_id_products", type_="foreignkey")
    with op.batch_alter_table("cabinet_inventory") as batch_op:
        batch_op.drop_constraint("uq_cabinet_inventory_cabinet_product", type_="unique")
        batch_op.drop_constraint("fk_cabinet_inventory_product_id_products", type_="foreignkey")
        batch_op.drop_index("ix_cabinet_inventory_product_id")
        batch_op.drop_column("product_id")
    op.drop_index("ix_products_ai_class", table_name="products")
    op.drop_index("ix_products_sku", table_name="products")
    op.drop_table("products")
