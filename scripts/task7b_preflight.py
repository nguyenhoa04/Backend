#!/usr/bin/env python3
"""Preparation only: source identity, new disposable TEST stores and flag-OFF audit.

No command starts Backend/Pi, enables a debt flag, or accesses hardware. Existing
DBs are never migrated. Secrets stay in a private disposable directory, outside Git.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
REVISION = '20261017_0019'
APPLICATION_ID = 0x53564D54  # SVMT: new TEST database only
TERMS = ROOT / 'docs/fixtures/task7b-test-terms.txt'
GENERATED = {'.git', '.dart_tool', '.venv', '.venv313', '.pytest_cache', '__pycache__',
             'build', 'build_macos', 'dist', 'node_modules', 'managed_components',
             '.aws', '.codex', '.agents', 'logs', 'log', 'coverage', 'Pods', '.gradle',
             '.idea', '.vscode', 'ephemeral', '.flutter-plugins-dependencies'}
SOURCE_SUFFIXES = {'.py', '.dart', '.c', '.h', '.cpp', '.hpp', '.cmake', '.yaml',
                   '.yml', '.toml', '.ini', '.json', '.xml', '.gradle', '.kts', '.kt',
                   '.java', '.swift', '.m', '.mm', '.plist', '.xcconfig', '.sh', '.sql',
                   '.png', '.jpg', '.jpeg', '.svg', '.webp', '.html', '.css', '.js',
                   '.lock', '.csv', '.manifest'}
ARTIFACT_SUFFIXES = {'.eim', '.onnx', '.tflite', '.pt', '.apk', '.aab'}


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args]).decode('utf-8')


def source_allowed(name):
    path = Path(name)
    lower = name.lower()
    if path.name in {'.gitmodules', '.gitignore', '.gitattributes'}:
        return True
    if path.parts and path.parts[0] == 'docs' and name != 'docs/fixtures/task7b-test-terms.txt':
        return False
    if any(part in GENERATED or part.startswith('build_') for part in path.parts):
        return False
    if path.name.startswith('.') or '.env' in path.name.lower():
        return False
    if any(term in lower for term in ('credentials', 'secret', 'service-account', 'service_account', 'private_key', 'keystore', 'token_storage_data', 'local.properties', 'google-services.json', 'googleservice-info.plist')):
        return False
    if path.name.startswith('sdkconfig') or path.name.endswith(('.g.dart', '.freezed.dart')):
        return False
    if path.name in {'pubspec.lock', 'dependencies.lock', 'CMakeLists.txt', 'Makefile', 'Dockerfile', '.gitmodules'}:
        return True
    if name == 'docs/fixtures/task7b-test-terms.txt':
        return True
    if path.suffix == '.txt':
        return path.name.startswith('requirements') or path.name == 'CMakeLists.txt'
    if path.suffix.lower() in SOURCE_SUFFIXES:
        return not path.name.startswith(('generated_', 'Generated'))
    return False


def fresh_directory(target):
    target = Path(target).expanduser().absolute()
    temp_roots = [Path(tempfile.gettempdir()).resolve(), Path('/private/tmp').resolve(), Path('/tmp').resolve()]
    parent = target.parent.resolve(strict=True)
    if not any(parent == tmp or parent.is_relative_to(tmp) for tmp in temp_roots):
        raise ValueError('Use a new directory below the OS temporary directory.')
    if not target.name.startswith('task7b-') or target.is_symlink():
        raise ValueError('New output directory name must start with task7b-.')
    target.mkdir(mode=0o700, exist_ok=False)
    return target.resolve()


def write_private(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as output:
        output.write(json.dumps(value, indent=2, sort_keys=True) + '\n')


def manifest(output, extra_artifacts=()):
    target = fresh_directory(output)
    entries, repositories, artifacts = [], {}, []
    for scope, repo in (('root', ROOT), ('firmware', ROOT / 'firmware')):
        if not (repo / '.git').exists():
            repositories[scope] = {'available': False}
            continue
        names = git(repo, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').split('\0')
        for name in sorted(set(names)):
            path = repo / name
            if not name or not source_allowed(name) or not path.is_file() or path.is_symlink():
                continue
            if path.suffix == '.json':
                # Omit common credential-bearing JSON even when its filename looks harmless.
                import re
                if re.search(r'"(?:password|secret_key|device_key|api_key|private_key|access_token|refresh_token)"\s*:\s*"[^"\s]', path.read_text(errors='replace'), re.I):
                    continue
            if not path.resolve().is_relative_to(repo.resolve()):
                raise ValueError('Source symlink/path escaped repository')
            entries.append({'scope': scope, 'path': name, 'sha256': digest(path),
                            'executable': bool(path.stat().st_mode & 0o111)})
        status = git(repo, 'status', '--porcelain=v1', '--untracked-files=all')
        (target / f'{scope}-status.txt').write_text(status)
        # Metadata records paths/statistics, never raw patches or secret content.
        (target / f'{scope}-diff-stat.txt').write_text(git(repo, 'diff', '--stat'))
        (target / f'{scope}-staged-stat.txt').write_text(git(repo, 'diff', '--cached', '--stat'))
        repositories[scope] = {'available': True, 'head': git(repo, 'rev-parse', 'HEAD').strip(),
            'branch': git(repo, 'branch', '--show-current').strip(), 'dirty': bool(status),
            'status_sha256': digest(target / f'{scope}-status.txt')}
    # No timestamp, absolute checkout path, or generated artifact in canonical source identity.
    payload = {'format': 'task7b-source-manifest-v1', 'policy': 'allowlisted source + assets + TEST terms; no secrets/env/db/log/generated files; no symlinks',
               'files': sorted(entries, key=lambda entry: (entry['scope'], entry['path']))}
    body = canonical(payload)
    (target / 'source-manifest.json').write_bytes(body)
    build_id = hashlib.sha256(body).hexdigest()
    (target / 'source-manifest.sha256').write_text(build_id + '  source-manifest.json\n')
    # Separate inventory only: these bytes do not prove what is deployed/flashed.
    candidates = []
    for base in (ROOT / 'edge/pi_gateway', ROOT / 'mobile/build/app/outputs', ROOT / 'firmware/esp32_node_1'):
        if base.exists():
            candidates.extend(path for path in base.rglob('*') if path.is_file() and not path.is_symlink()
                and '.git' not in path.parts and (path.suffix in ARTIFACT_SUFFIXES or path.name in ('esp32_node.bin', 'esp32_node.elf')))
    for supplied in extra_artifacts:
        supplied = Path(supplied).absolute()
        if supplied.is_symlink() or not supplied.is_file() or supplied.suffix not in ARTIFACT_SUFFIXES | {'.bin', '.elf'}:
            raise ValueError('Explicit artifact must be an existing nonsymlink model/build binary.')
        candidates.append(supplied)
    for path in sorted(set(candidates)):
        artifacts.append({'path': path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path), 'bytes': path.stat().st_size,
                          'sha256': digest(path), 'provenance': 'local candidate only; deployed identity UNVERIFIED'})
    metadata = {'repositories': repositories, 'source_sha256': build_id,
        'pi_revision': 'edge/pi_gateway is in the root repository; root HEAD plus its dirty source entries apply',
        'physical_pi_revision': 'UNVERIFIED: collect this manifest on the actual Pi before approval',
        'firmware_gitlink': git(ROOT, 'ls-tree', 'HEAD', 'firmware').strip(),
        'artifacts': artifacts,
        'limits': ['Dirty trees are not identified by HEAD alone.', 'Ignored/unavailable files and external model paths are not assumed.',
                   'SDK/toolchains, installed wheels, OS libraries, physical calibration/NVS and deployed binaries are not certified by this source digest.',
                   'Generated artifacts are excluded from source identity; listed candidate binaries may be stale.',
                   'Private configuration must be reviewed separately without publishing secrets.']}
    write_private(target / 'build-metadata.json', metadata)
    print(json.dumps({'directory': str(target), 'source_sha256': build_id, 'source_files': len(entries),
                      'dirty': {key: value.get('dirty') for key, value in repositories.items()},
                      'candidate_artifacts': len(artifacts)}, indent=2))
    return target


def configure_fixture_environment(directory, test_id):
    env = {'DATABASE_URL': 'sqlite:///' + str(directory / 'backend-test.sqlite'),
        'SECRET_KEY': uuid4().hex + uuid4().hex, 'PI_SHARED_API_KEY': uuid4().hex,
        'AUTO_CREATE_TABLES': 'false', 'AUTO_PAY_ON_FINALIZE': 'true', 'REDIS_ENABLED': 'false',
        'ALLOW_LEGACY_SHARED_DEVICE_KEY': 'false', 'DEBUG': 'false',
        'DEBT_SETTLEMENT_ENABLED': 'false', 'DEBT_PROCESSING_JOB_ENABLED': 'false',
        'PURCHASE_TERMS_VERSION': 'TEST-ONLY-' + test_id,
        'PYTHONDONTWRITEBYTECODE': '1'}
    os.environ.update(env)
    return env


def prepare(output):
    directory = fresh_directory(output)
    test_id = uuid4().hex
    env = configure_fixture_environment(directory, test_id)
    sys.path.insert(0, str(ROOT / 'backend'))
    sys.path.insert(0, str(ROOT / 'scripts'))
    from alembic import command
    from alembic.config import Config
    from app.core.config import settings
    assert settings.DEBT_SETTLEMENT_ENABLED is False and settings.DEBT_PROCESSING_JOB_ENABLED is False
    assert settings.DATABASE_URL == env['DATABASE_URL']
    config = Config()
    config.set_main_option('script_location', str(ROOT / 'backend/migrations'))
    command.upgrade(config, REVISION)
    from app.db.session import SessionLocal, engine
    from app.models.cabinet import Cabinet
    from app.models.user import UserRole
    from app.core.security import hash_secret
    from app.services.user_service import UserService
    from app.services.wallet_service import WalletService
    from app.schemas.user import UserCreateRequest
    from seed_demo import ensure_demo_inventory
    cabinet_code = 'CAB-TEST-' + test_id[:12]
    device_code = 'PI-' + cabinet_code
    device_key = uuid4().hex + uuid4().hex
    cases = {}
    with SessionLocal() as db:
        cabinet = Cabinet(cabinet_code=cabinet_code, name='TEST ONLY Task 7B',
            device_code=device_code, device_api_key_hash=hash_secret(device_key))
        db.add(cabinet)
        db.commit()
        cabinet_id = str(cabinet.id)
        for label in ('admin', 'baseline', 'full', 'partial', 'review', 'zero', 'minimum', 'consent'):
            password = 'TEST-' + uuid4().hex
            email = f'{label}-{test_id}@task7b.example.com'
            user = UserService(db).create_user(UserCreateRequest(email=email, full_name='TEST ONLY ' + label, password=password))
            if label == 'admin':
                user.role = UserRole.ADMIN
                db.commit()
            wallet = WalletService(db).create_wallet(user.id, currency='VND')
            cases[label] = {'email': email, 'password': password, 'user_id': str(user.id), 'wallet_id': str(wallet.id)}
    # This existing routine is called ONLY after proving a newly created disposable DB.
    # No production seed/reset command is invoked. Catalog/calibration come from source.
    ensure_demo_inventory(cabinet_code)
    database = directory / 'backend-test.sqlite'
    with closing(sqlite3.connect(database)) as db:
        assert db.execute('PRAGMA application_id').fetchone()[0] == 0
        db.execute(f'PRAGMA application_id={APPLICATION_ID}')
        db.commit()
    (directory / 'test-terms.txt').write_bytes(TERMS.read_bytes())
    marker = {'scope': 'TASK7B_DISPOSABLE_TEST_ONLY', 'test_id': test_id,
        'database': str(database), 'device': database.stat().st_dev, 'inode': database.stat().st_ino,
        'revision': REVISION, 'cabinet_code': cabinet_code, 'cabinet_id': cabinet_id,
        'terms_version': env['PURCHASE_TERMS_VERSION'], 'terms_sha256': digest(directory / 'test-terms.txt'),
        'flags_at_creation': {'DEBT_SETTLEMENT_ENABLED': False, 'DEBT_PROCESSING_JOB_ENABLED': False},
        'legal_approval': False, 'terms_registry_configured': False}
    write_private(directory / 'workspace.json', marker)
    write_private(directory / 'private-credentials.json', {'cases': cases, 'device_code': device_code, 'device_key': device_key})
    env.update(TEST_SPACE=str(directory), TEST_CABINET_CODE=cabinet_code, TEST_CABINET_ID=cabinet_id,
               TEST_DEVICE_CODE=device_code, TEST_DEVICE_KEY=device_key)
    descriptor = os.open(directory / 'private-backend-env.sh', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as shell:
        shell.write('# TEST ONLY. Contains private test credentials. Never copy to production.\n')
        for key, value in sorted(env.items()):
            shell.write(f'export {key}={shlex.quote(value)}\n')
    engine.dispose()
    print(json.dumps({'workspace': str(directory), 'test_id': test_id, 'revision': REVISION,
                      'debt_enabled': False, 'scheduler_enabled': False, 'approved_terms': False}, indent=2))
    return directory


def check_database(workspace):
    directory = Path(workspace).resolve(strict=True)
    if directory.is_relative_to(ROOT) or not directory.name.startswith('task7b-'):
        raise ValueError('Not an external task7b disposable workspace')
    marker = json.loads((directory / 'workspace.json').read_text())
    if marker.get('scope') != 'TASK7B_DISPOSABLE_TEST_ONLY':
        raise ValueError('Wrong workspace scope')
    expected = directory / 'backend-test.sqlite'
    database = Path(marker['database']).resolve(strict=True)
    if database != expected or expected.is_symlink():
        raise ValueError('Wrong database identity/path')
    if (database.stat().st_dev, database.stat().st_ino) != (marker['device'], marker['inode']):
        raise ValueError('Database file replaced: review restore identity before use')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        assert db.execute('PRAGMA application_id').fetchone()[0] == APPLICATION_ID
        assert db.execute('SELECT version_num FROM alembic_version').fetchone()[0] == REVISION
        cabinet = db.execute('SELECT id FROM cabinets WHERE cabinet_code=?', (marker['cabinet_code'],)).fetchone()
        assert cabinet and cabinet[0].replace('-', '') == marker['cabinet_id'].replace('-', '')
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
    return marker


def rollback_probe(output):
    """Verify rollback protection in a new TEST store with flags FALSE throughout."""
    directory = prepare(output)
    marker = check_database(directory)
    from app.db.session import SessionLocal
    from app.core.config import settings
    from app.models.order import Order, OrderStatus, OrderPaymentStatus
    from app.models.debt import Debt, DebtStatus
    from app.models.debt_repayment import DebtRepayment
    from app.models.wallet import Wallet
    from app.models.wallet_transaction import WalletTransaction
    from app.services.unlock_guard_service import UnlockGuardService
    from app.core.exceptions import UnlockValidationError
    from app.core.security import create_access_token
    from sqlalchemy import select, func
    from fastapi.testclient import TestClient
    from main import app
    credentials = json.loads((directory / 'private-credentials.json').read_text())['cases']
    from uuid import UUID
    user_id = UUID(credentials['partial']['user_id'])
    other_id = UUID(credentials['full']['user_id'])
    with SessionLocal() as db:
        normal = Order(user_id=user_id, wallet_id=UUID(credentials['partial']['wallet_id']),
            order_code='TEST-OFF-' + uuid4().hex[:12], status=OrderStatus.CONFIRMED,
            payment_status=OrderPaymentStatus.UNPAID, subtotal_amount=10000, final_amount=10000)
        # Negative fixture only, NOT asserted to be reachable through normal settlement.
        inconsistent = Order(user_id=other_id, wallet_id=UUID(credentials['full']['wallet_id']),
            order_code='TEST-NEGATIVE-' + uuid4().hex[:12], status=OrderStatus.COMPLETED,
            payment_status=OrderPaymentStatus.PAID, subtotal_amount=10000, final_amount=10000)
        db.add_all([normal, inconsistent]); db.flush()
        debts = [Debt(user_id=identity, order_id=order.id, original_amount=10000, remaining_amount=10000, status=DebtStatus.OPEN)
                 for identity, order in ((user_id, normal), (other_id, inconsistent))]
        db.add_all(debts); db.commit()
    assert not settings.DEBT_SETTLEMENT_ENABLED and not settings.DEBT_PROCESSING_JOB_ENABLED
    headers = {'Authorization': 'Bearer ' + create_access_token(str(user_id)), 'Idempotency-Key': 'TEST-flag-off-topup'}
    with TestClient(app) as client:
        before = client.get('/api/v1/debts/summary', headers=headers).json()
        assert 'OUTSTANDING_DEBT' in before['blockers'] and not before['purchase_eligible']
        path = f'/api/v1/wallets/users/{user_id}/topup'
        first = client.post(path, headers=headers, json={'amount': '50000'})
        replay = client.post(path, headers=headers, json={'amount': '50000'})
        assert first.status_code == replay.status_code == 200 and first.json() == replay.json()
        summary = client.get('/api/v1/debts/summary', headers=headers)
        listing = client.get('/api/v1/debts', headers=headers)
        assert summary.status_code == listing.status_code == 200
    with SessionLocal() as db:
        remaining = db.scalar(select(Debt.remaining_amount).where(Debt.user_id == user_id))
        balance = db.get(Wallet, UUID(credentials['partial']['wallet_id'])).balance
        allocations = db.scalar(select(func.count()).select_from(DebtRepayment))
        try:
            UnlockGuardService(db).validate(user_id, UUID(marker['cabinet_id']))
            normal_reason = None
        except UnlockValidationError as error:
            normal_reason = error.code
        db.rollback()
        try:
            UnlockGuardService(db).validate(other_id, UUID(marker['cabinet_id']))
            negative_reason = None
        except UnlockValidationError as error:
            negative_reason = error.code
        db.rollback()
    outcome = {'scope': 'TEST ONLY; flags never enabled', 'assessment': 'PASS: rollback safety only',
        'normal_debt_persists': listing.json()['total'] == 1,
        'owner_scoped_rest_queryable': summary.status_code == listing.status_code == 200,
        'wallet_after_flag_off_topup': int(balance), 'remaining_debt': remaining, 'repayment_allocations': allocations,
        'repayable_via_current_topup_api_with_flag_off': remaining == 0 and allocations == 1,
        'normal_debt_backed_order_blocked_before_topup': before['primary_reason'],
        'normal_order_after_repayment_blocked_by': normal_reason,
        'negative_fixture': 'PAID order plus OPEN debt is DB-permitted but financially inconsistent; not a normal settled order',
        'negative_fixture_guard_allowed': negative_reason is None,
        'unconditional_outstanding_debt_guard_with_flag_off': negative_reason == 'OUTSTANDING_DEBT',
        'physical_testing_approved': False}
    assert outcome['normal_debt_persists'] and outcome['owner_scoped_rest_queryable']
    assert int(balance) == 40000 and remaining == 0 and allocations == 1
    assert normal_reason == 'INSUFFICIENT_BALANCE_TO_UNLOCK'
    assert negative_reason == 'OUTSTANDING_DEBT'
    write_private(directory / 'rollback-findings.json', outcome)
    print(json.dumps(outcome, indent=2))
    return 0  # Automated rollback gate only; grants no hardware/activation approval.


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('manifest', 'prepare', 'rollback-probe'):
        command = commands.add_parser(name)
        command.add_argument('--output', required=True, type=Path, help='New task7b-* directory under OS temp; never reused')
        if name == 'manifest': command.add_argument('--artifact', action='append', default=[], type=Path)
    command = commands.add_parser('check-db')
    command.add_argument('--workspace', required=True, type=Path)
    args = parser.parse_args()
    if args.command == 'manifest': manifest(args.output, args.artifact)
    elif args.command == 'prepare': prepare(args.output)
    elif args.command == 'check-db': print(json.dumps(check_database(args.workspace), indent=2))
    else: return rollback_probe(args.output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
