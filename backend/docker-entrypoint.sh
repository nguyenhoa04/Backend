#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  alembic upgrade head
elif [ "${AUTO_CREATE_TABLES:-true}" = "true" ]; then
  # Same as the app's startup hook, but done here so the seed below has tables.
  python -c "from app.db.base import Base; from app.db.session import engine; Base.metadata.create_all(bind=engine)"
fi

if [ "${SEED_DEMO:-false}" = "true" ]; then
  python -m scripts.seed_demo
fi

exec "$@"
