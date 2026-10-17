"""Unique commerce event identities and monotonic authoritative cart versions."""
from typing import Sequence, Union
import json

from alembic import op
import sqlalchemy as sa

revision: str = "20261006_0014"
down_revision: Union[str, Sequence[str], None] = "20260928_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    rows = connection.execute(sa.text(
        "SELECT id, payload_json FROM device_events WHERE CAST(event_type AS TEXT) = 'product_interaction'"
    )).fetchall()
    seen = set()
    identities = []
    for row in rows:
        body = json.loads(row.payload_json) if isinstance(row.payload_json, str) else row.payload_json or {}
        identity = body.get("event_id")
        if identity is None:
            continue  # Pre-fusion history remains readable.
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 255 or identity in seen:
            raise RuntimeError("Review duplicate/invalid historical product event_id before migration; history was not modified.")
        seen.add(identity)
        identities.append((row.id, identity))
    with op.batch_alter_table("device_events") as batch:
        batch.add_column(sa.Column("event_id", sa.String(255), nullable=True))
        batch.create_unique_constraint("uq_device_events_event_id", ["event_id"])
    for row_id, identity in identities:
        connection.execute(sa.text("UPDATE device_events SET event_id = :identity WHERE id = :row_id"),
                           {"identity": identity, "row_id": row_id})
    with op.batch_alter_table("session_carts") as batch:
        batch.add_column(sa.Column("cart_version", sa.Integer(), nullable=False, server_default="0"))
        batch.create_check_constraint("ck_session_carts_cart_version_non_negative", "cart_version >= 0")
    # Existing projections start at 1; new carts start at 0 before their first mutation.
    connection.execute(sa.text("UPDATE session_carts SET cart_version = 1"))


def downgrade() -> None:
    with op.batch_alter_table("session_carts") as batch:
        batch.drop_constraint("ck_session_carts_cart_version_non_negative", type_="check")
        batch.drop_column("cart_version")
    with op.batch_alter_table("device_events") as batch:
        batch.drop_constraint("uq_device_events_event_id", type_="unique")
        batch.drop_column("event_id")
