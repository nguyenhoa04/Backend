#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  # A database built by create_all (AUTO_CREATE_TABLES) has the tables but no migration history,
  # so `alembic upgrade head` would fail on "relation already exists". Say so plainly instead.
  python - <<'PY'
import sys
from sqlalchemy import inspect
from app.db.session import engine

tables = set(inspect(engine).get_table_names())
if "users" in tables and "alembic_version" not in tables:
    sys.exit(
        "This database was created without migrations (AUTO_CREATE_TABLES), so Alembic cannot manage it.\n"
        "For the Docker demo stack, reset it once: docker compose down -v && docker compose up --build\n"
        "(demo data is re-seeded). To keep the data instead, set RUN_MIGRATIONS=false."
    )
PY
  alembic upgrade head
elif [ "${AUTO_CREATE_TABLES:-true}" = "true" ]; then
  # Same as the app's startup hook, but done here so the seed below has tables.
  python -c "from app.db.base import Base; from app.db.session import engine; Base.metadata.create_all(bind=engine)"
fi

if [ "${SEED_DEMO:-false}" = "true" ]; then
  python -m scripts.seed_demo
fi

exec "$@"
