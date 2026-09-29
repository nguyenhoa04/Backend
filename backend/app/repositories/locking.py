from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session


def lock_and_refresh(db: Session, instance: Any) -> None:
    """Take a row lock on `instance` (SELECT ... FOR UPDATE on its primary key only) and reload it.

    Locking the bare row avoids Postgres rejecting FOR UPDATE on the outer joins that eager
    loading adds, which is what `db.refresh(instance, with_for_update=True)` would emit.
    SQLite ignores FOR UPDATE, so this is a plain refresh in tests.
    """
    model = type(instance)
    instance_id: UUID = instance.id
    db.execute(select(model.id).where(model.id == instance_id).with_for_update())
    db.refresh(instance)
