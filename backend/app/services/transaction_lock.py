"""Reserve SQLite's writer; use row locks on PostgreSQL. Never commit here."""
from sqlalchemy import select, update


def lock_row(db, model, identity):
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE. Reserve its writer before inspecting state,
        # including when the request dependency has already read a user/order.
        db.execute(update(model).where(model.id == identity)
                   .values(id=model.id, updated_at=model.updated_at).execution_options(synchronize_session=False))
    return db.scalar(select(model).where(model.id == identity).with_for_update()
                     .execution_options(populate_existing=True))
