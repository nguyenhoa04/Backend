"""Back up an explicitly selected SQLite database; migrate only a new private copy.

Never discovers a live database by guessing, changes .env, starts an API, or
publishes terms. The source is opened read-only. Retained artifacts may contain
personal data and are created with private permissions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
REVISIONS = ("20261016_0016", "20261016_0017", "20261016_0018", "20261017_0019")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def snapshot(path):
    """Compare all row values without including customer data in the report."""
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        tables = {}
        for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
            rows = sorted(repr(row).encode("utf-8") for row in db.execute(f"SELECT * FROM {quote(name)}"))
            hasher = hashlib.sha256()
            for row in rows:
                hasher.update(len(row).to_bytes(8, 'big'))
                hasher.update(row)
            tables[name] = dict(rows=len(rows), sha256=hasher.hexdigest(), schema=sql)
        return dict(tables=tables,
            revision=[row[0] for row in db.execute('SELECT version_num FROM alembic_version')],
            integrity=[row[0] for row in db.execute('PRAGMA integrity_check')],
            foreign_key_violations=len(db.execute('PRAGMA foreign_key_check').fetchall()))


def unchanged_rows(before, path):
    """Check historical rows/schema; migrations may not insert business data."""
    after = snapshot(path)
    changed = [name for name, state in before['tables'].items()
               if name != 'alembic_version' and after['tables'].get(name) != state]
    if changed or after['integrity'] != ['ok'] or after['foreign_key_violations']:
        raise RuntimeError(f'Historical data/schema or integrity changed: {changed}')
    return after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='Explicit SQLite candidate; not inferred as live')
    parser.add_argument('--minimum-wallet-balance', type=int, default=50000,
                        help='Process-only rehearsal threshold; never changes .env')
    args = parser.parse_args()
    if args.minimum_wallet_balance < 0:
        parser.error('--minimum-wallet-balance must be nonnegative')
    source = args.source.resolve(strict=True)
    os.umask(0o077)
    directory = Path(tempfile.mkdtemp(prefix='debt-runtime-rehearsal-', dir='/private/tmp'))
    backup, migrated = directory / 'source-backup.db', directory / 'migrated-copy.db'
    print(f'Private rehearsal directory: {directory}', flush=True)
    watched = [source, Path(str(source)+'-wal'), Path(str(source)+'-shm'), ROOT/'.env', ROOT/'backend/.env']
    initial_hashes = {str(p): digest(p) if p.is_file() else None for p in watched}
    result = dict(source=str(source), source_is_confirmed_live=False,
        inspected_at=datetime.now(timezone.utc).isoformat(), migration_results=[],
        backup=str(backup), migrated=str(migrated), live_activated=False)
    try:
        # SQLite backup handles a WAL-backed database consistently; never copy
        # only the main file of a live WAL database. No writes to the source DB.
        with sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=10) as src:
            with sqlite3.connect(backup) as dst:
                src.backup(dst, pages=256, sleep=0.05)
        result['backup_sha256'] = digest(backup)
        before = snapshot(backup)
        result['before'] = before
        if before['revision'] != ['20261008_0015']:
            raise RuntimeError(f'Expected explicitly reviewed 0015 baseline, got {before["revision"]}')
        if before['integrity'] != ['ok'] or before['foreign_key_violations']:
            raise RuntimeError('Repair source integrity/FK issues in a separately approved workflow')
        backup.chmod(0o400)
        shutil.copyfile(backup, migrated)
        env = os.environ.copy()
        for key in list(env):
            if key.startswith('DEBT_') and key.endswith('POSTGRES_URL'):
                del env[key]
        env.update(DATABASE_URL=f'sqlite:///{migrated}', AUTO_CREATE_TABLES='false',
            DEBT_SETTLEMENT_ENABLED='true', AUTO_PAY_ON_FINALIZE='true',
            MIN_WALLET_BALANCE_TO_UNLOCK=str(args.minimum_wallet_balance), DEBT_PROCESSING_JOB_ENABLED='false',
            REDIS_ENABLED='false', PYTHONDONTWRITEBYTECODE='1')
        for revision in REVISIONS:
            log = directory / f'migration-{revision}.log'
            with log.open('w') as output:
                completed = subprocess.run([sys.executable, '-B', '-m', 'alembic', 'upgrade', revision],
                    cwd=ROOT/'backend', env=env, stdout=output, stderr=subprocess.STDOUT)
            step = dict(revision=revision, exit_code=completed.returncode, log=str(log))
            result['migration_results'].append(step)
            if completed.returncode:
                raise RuntimeError(f'Migration {revision} failed; inspect private log')
            after = unchanged_rows(before, migrated)
            if after['revision'] != [revision]:
                raise RuntimeError('Unexpected Alembic revision')
            step.update(historical_data_preserved=True, integrity='ok', foreign_key_violations=0)
            print(f'{revision}: passed; historical rows/schema unchanged', flush=True)
        result['after'] = after
        # A second upgrade must be a no-op, including registry/consent state.
        with (directory/'upgrade-repeat.log').open('w') as output:
            repeated = subprocess.run([sys.executable, '-B', '-m', 'alembic', 'upgrade', 'head'],
                cwd=ROOT/'backend', env=env, stdout=output, stderr=subprocess.STDOUT)
        result['repeat_upgrade_exit'] = repeated.returncode
        if repeated.returncode or snapshot(migrated) != after:
            raise RuntimeError('Repeated upgrade changed the migrated database')
        with sqlite3.connect(migrated.as_uri()+'?mode=ro', uri=True) as db:
            result['legal_state'] = dict(
                documents=db.execute('SELECT count(*) FROM terms_documents').fetchone()[0],
                approved=db.execute("SELECT count(*) FROM terms_documents WHERE status='APPROVED'").fetchone()[0],
                consent_evidence=db.execute('SELECT count(*) FROM terms_consent_evidence').fetchone()[0],
                legacy_acceptances=db.execute('SELECT count(*) FROM terms_acceptances').fetchone()[0],
                policy_generation=db.execute('SELECT generation FROM terms_policy_state WHERE id=1').fetchone()[0])
        result['proposal'] = {key: env[key] for key in ('DATABASE_URL','AUTO_CREATE_TABLES',
            'DEBT_SETTLEMENT_ENABLED','AUTO_PAY_ON_FINALIZE','MIN_WALLET_BALANCE_TO_UNLOCK',
            'DEBT_PROCESSING_JOB_ENABLED','REDIS_ENABLED')}
        (directory/'rehearsal.env').write_text(''.join(f'{key}={value}\n' for key,value in result['proposal'].items()))
        result['success'] = True
    except Exception as exc:
        result.update(success=False, error=str(exc))
        print(f'Rehearsal failed: {exc}', flush=True)
    finally:
        final_hashes = {str(p): digest(p) if p.is_file() else None for p in watched}
        result['source_and_env_unchanged'] = initial_hashes == final_hashes
        result['source_file_hashes_before'] = initial_hashes
        result['source_file_hashes_after'] = final_hashes
        if initial_hashes != final_hashes:
            result['success'] = False
        (directory/'results.json').write_text(json.dumps(result, indent=2)+'\n')
        print(f'Results: {directory / "results.json"}', flush=True)
    return 0 if result.get('success') else 1


if __name__ == '__main__':
    raise SystemExit(main())
