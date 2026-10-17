#!/usr/bin/env python3
"""Backup/restore rehearsal ONLY for new private TEST stores. No persistent targets.

SQLite CLI .backup/.restore plus optional fresh private PostgreSQL pg_dump/restore.
Never starts application/hardware services or enables either debt flag.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4
from task7b_preflight import ROOT, check_database, fresh_directory, write_private


def run(command, output, name, env=None, cwd=None):
    with (output / (name + '.log')).open('w') as log:
        result = subprocess.run(command, env=env, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=90)
    if result.returncode:
        raise RuntimeError(f'{name} failed; inspect private log {(output / (name + ".log"))}')


def sqlite_snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        db.execute('BEGIN')
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        result = {}
        for name in names:
            # Names originate solely in the inspected TEST database catalog.
            quoted = '"' + name.replace('"', '""') + '"'
            values = sorted([repr(tuple(row)) for row in db.execute('SELECT * FROM ' + quoted)])
            result[name] = {'rows': len(values), 'sha256': hashlib.sha256('\n'.join(values).encode()).hexdigest()}
        db.rollback()
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--postgres', action='store_true')
    args = parser.parse_args()
    marker = check_database(args.workspace)
    output = fresh_directory(args.output)
    sqlite = shutil.which('sqlite3')
    if not sqlite: raise RuntimeError('sqlite3 CLI is required')
    source = Path(marker['database'])
    backup, restore = output / 'backend.backup.sqlite', output / 'backend.restore.sqlite'
    if any("'" in str(path) or '\n' in str(path) for path in (source, backup, restore)):
        raise ValueError('Use quote-free TEST paths for SQLite dot commands')
    before = sqlite_snapshot(source)
    run([sqlite, '-readonly', str(source), f".backup '{backup}'"], output, 'sqlite-backup')
    run([sqlite, str(restore), f".restore '{backup}'"], output, 'sqlite-restore')
    assert before == sqlite_snapshot(backup) == sqlite_snapshot(restore)
    report = {'scope': 'DISPOSABLE TEST ONLY', 'sqlite_backup_restore': 'PASS', 'sqlite_tables': len(before),
              'persistent_stores_touched': False, 'postgres': 'NOT_REQUESTED'}
    started, pg_ctl, cluster = False, None, output / 'pg-data'
    try:
        if args.postgres:
            bins = {name: shutil.which(name) for name in ('initdb', 'pg_ctl', 'createdb', 'pg_dump', 'pg_restore')}
            if not all(bins.values()): raise RuntimeError('PostgreSQL client/server binaries required in PATH')
            pg_ctl = bins['pg_ctl']
            socket = output / 'socket'; socket.mkdir(mode=0o700)
            run([bins['initdb'], '-D', str(cluster), '-U', 'task7b', '-A', 'trust', '--no-locale', '-E', 'UTF8'], output, 'pg-init')
            started = True
            run([pg_ctl, '-D', str(cluster), '-l', str(output / 'pg-server.log'), '-w', '-t', '20', 'start', '-o',
                 f"-h '' -k {socket} -p 55479 -c unix_socket_permissions=0700"], output, 'pg-start')
            source_name, target_name = 'task7b_source_' + uuid4().hex[:12], 'task7b_restore_' + uuid4().hex[:12]
            for name in (source_name, target_name):
                run([bins['createdb'], '-h', str(socket), '-p', '55479', '-U', 'task7b', name], output, name + '-create')
            def url(name, driver=False):
                return ('postgresql+psycopg' if driver else 'postgresql') + f'://task7b@/{name}?host={socket}&port=55479'
            env = {**os.environ, 'DATABASE_URL': url(source_name, True), 'DEBT_SETTLEMENT_ENABLED': 'false',
                   'DEBT_PROCESSING_JOB_ENABLED': 'false', 'AUTO_CREATE_TABLES': 'false', 'PYTHONDONTWRITEBYTECODE': '1', 'REDIS_ENABLED': 'false'}
            run([sys.executable, '-B', '-m', 'alembic', 'upgrade', 'head'], output, 'pg-migrate', env, ROOT / 'backend')
            seed = '''
from decimal import Decimal
from uuid import uuid4
from app.db import base
from app.db.session import SessionLocal
from app.core.config import settings
from app.models.user import User
from app.models.wallet import Wallet
from app.services.wallet_service import WalletService
assert not settings.DEBT_SETTLEMENT_ENABLED and not settings.DEBT_PROCESSING_JOB_ENABLED
with SessionLocal() as db:
    user=User(email=str(uuid4())+'@example.com',full_name='TEST ONLY backup fixture',password_hash='TEST ONLY no login')
    db.add(user);db.flush();db.add(Wallet(user_id=user.id));db.commit()
    WalletService(db).topup_wallet(user.id,Decimal(50000),idempotency_key='TEST-ONLY-backup')
'''
            run([sys.executable, '-B', '-c', seed], output, 'pg-seed-test-only', env, ROOT / 'backend')
            dump = output / 'backend.dump'
            run([bins['pg_dump'], '--dbname', url(source_name), '--format=custom', '--serializable-deferrable', '--file', str(dump)], output, 'pg-dump')
            run([bins['pg_restore'], '--dbname', url(target_name), '--single-transaction', '--exit-on-error', '--no-owner', '--no-acl', str(dump)], output, 'pg-restore')
            from sqlalchemy import create_engine, inspect, text
            def snapshot(name):
                engine = create_engine(url(name, True))
                try:
                    with engine.connect() as db:
                        assert db.scalar(text('SELECT current_database()')) == name
                        tables = inspect(db).get_table_names()
                        result = {}
                        for table in sorted(tables):
                            quoted = db.dialect.identifier_preparer.quote(table)
                            values = sorted([json.dumps(list(row), default=str) for row in db.execute(text('SELECT * FROM ' + quoted))])
                            result[table] = {'rows': len(values), 'sha256': hashlib.sha256('\n'.join(values).encode()).hexdigest()}
                        return result
                finally:
                    engine.dispose()
            left, right = snapshot(source_name), snapshot(target_name)
            assert left == right
            report.update(postgres='PASS', postgres_tables=len(left), consistent_snapshot='pg_dump --serializable-deferrable',
                          restore_identity=target_name, restored_roles_grants='Not certified; no-owner/no-acl TEST restore')
    finally:
        if started:
            run([pg_ctl, '-D', str(cluster), '-w', '-t', '20', 'stop', '-m', 'fast'], output, 'pg-stop')
            report['private_postgres_stopped'] = True
        write_private(output / 'results.json', report)
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
