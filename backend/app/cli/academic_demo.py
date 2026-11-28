"""Create a NEW marked SQLite copy. Never migrate or modify the source database."""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4

from app.core.config import BACKEND_DIR
from app.services.academic_demo_service import isolated_path, demo_documents


def snapshot(connection):
    tables = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {name: hashlib.sha256(repr(sorted(connection.execute(
        'SELECT * FROM "' + name.replace('"', '""') + '"').fetchall(), key=repr)).encode()).hexdigest()
        for name in tables if name != 'alembic_version'}


def prepare(source):
    source = Path(source).resolve(strict=True)
    demo_documents()  # Verify pinned local documents before creating anything.
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original:
        revision = original.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        if revision not in {"20261019_0020", "20261022_0021"}:
            raise ValueError("Source must already be migrated to 0020 or 0021; original is never migrated.")
        tables = {r[0] for r in original.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for name in ("account_documents", "account_consent_events", "terms_documents", "terms_consent_evidence", "terms_acceptances", "academic_demo_environment"):
            if name in tables and original.execute(f"SELECT count(*) FROM {name}").fetchone()[0]:
                raise ValueError("Source contains official history or is already marked as a demo. Use a clean isolated seed.")
        folder = Path(tempfile.mkdtemp(prefix="grab-and-go-academic-demo-", dir="/private/tmp"))
        folder.chmod(0o700)
        backup = folder / "source-backup.db"
        with sqlite3.connect(backup) as copy:
            original.backup(copy)
    backup.chmod(0o400)
    target = isolated_path(folder / "runtime.db")
    with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as copy, sqlite3.connect(target) as runtime:
        copy.backup(runtime)
        before = snapshot(runtime)
    target.chmod(0o600)
    environment = dict(os.environ, DATABASE_URL=f"sqlite:///{target}", AUTO_CREATE_TABLES="false",
        ACADEMIC_DEMO_MODE="false", DEBT_SETTLEMENT_ENABLED="false", AUTO_PAY_ON_FINALIZE="false",
        DEBT_PROCESSING_JOB_ENABLED="false")
    subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "20261022_0021"],
                   cwd=BACKEND_DIR, env=environment, check=True)
    instance = uuid4()
    with sqlite3.connect(target) as runtime:
        after = snapshot(runtime)
        if any(after.get(name) != digest for name, digest in before.items()):
            raise RuntimeError("Copy verification failed; do not start this runtime.")
        if runtime.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or runtime.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Database integrity checks failed.")
        runtime.execute("INSERT INTO academic_demo_environment(id,instance_id,database_path) VALUES (1,?,?)", (instance.hex, str(target)))
    profile = folder / "academic-demo.env"
    profile.write_text(f"""# ISOLATED ACADEMIC DEMO ONLY. All wallet/debt units are simulated.
DATABASE_URL=sqlite:///{target}
ACADEMIC_DEMO_MODE=true
RUNTIME_ENVIRONMENT=local_academic
ACADEMIC_DEMO_INSTANCE_ID={instance}
AUTO_CREATE_TABLES=false
REGISTRATION_CONSENT_ENABLED=false
REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED=false
DEBT_SETTLEMENT_ENABLED=false
AUTO_PAY_ON_FINALIZE=false
MIN_WALLET_BALANCE_TO_UNLOCK=10000
DEBT_PROCESSING_JOB_ENABLED=false
REDIS_ENABLED=false
""")
    profile.chmod(0o600)
    print(f"Source unchanged: {source}\nRead-only backup: {backup}\nRuntime (0021): {target}\nProfile: {profile}\nPreserved tables: {len(before)}\nDebt/payment flags remain OFF.")
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    prepare(args.source)


if __name__ == "__main__":
    main()
