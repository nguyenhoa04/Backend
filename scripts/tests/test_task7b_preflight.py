from contextlib import closing
"""Offline preparation-tool checks only. No servers, proxy faults or hardware started."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import task7b_preflight as prep
import task7b_fault_proxy as proxy


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='task7b-unit-', dir='/private/tmp' if Path('/private/tmp').exists() else None)
        self.base = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()  # Only this newly created disposable unit-test tree.

    def run_tool(self, command, directory):
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'DEBT_SETTLEMENT_ENABLED': 'false', 'DEBT_PROCESSING_JOB_ENABLED': 'false'}
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/task7b_preflight.py'), command, '--output', str(directory)],
            env=env, capture_output=True, text=True, timeout=60)
        return result

    def fixture(self):
        directory = self.base / 'task7b-fixture'
        result = self.run_tool('prepare', directory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return directory

    def test_fixture_is_isolated_flags_off_without_approval_and_repeat_refuses(self):
        directory = self.fixture()
        marker = prep.check_database(directory)
        self.assertFalse(marker['legal_approval'])
        self.assertEqual(marker['flags_at_creation'], {'DEBT_SETTLEMENT_ENABLED': False, 'DEBT_PROCESSING_JOB_ENABLED': False})
        self.assertEqual((directory / 'private-credentials.json').stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(directory / 'backend-test.sqlite')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM terms_documents').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM terms_consent_evidence').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM wallet_transactions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT sum(balance) FROM wallets').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT unit_weight_grams,weight_tolerance_grams FROM products WHERE sku='pocky_strawberry_38g'").fetchone(), (54, 5))
        before = prep.digest(directory / 'backend-test.sqlite')
        self.assertNotEqual(self.run_tool('prepare', directory).returncode, 0)
        self.assertEqual(prep.digest(directory / 'backend-test.sqlite'), before)

    def test_wrong_database_identity_is_rejected_before_use(self):
        directory = self.fixture()
        marker = json.loads((directory / 'workspace.json').read_text())
        marker['database'] = str(self.base / 'another-test-db.sqlite')
        (self.base / 'another-test-db.sqlite').touch()
        (directory / 'workspace.json').write_text(json.dumps(marker))
        with self.assertRaises(ValueError): prep.check_database(directory)

    def test_flag_off_audit_verifies_repayment_and_independent_debt_guard(self):
        directory = self.base / 'task7b-probe'
        result = self.run_tool('rollback-probe', directory)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        findings = json.loads((directory / 'rollback-findings.json').read_text())
        self.assertEqual(findings['assessment'], 'PASS: rollback safety only')
        self.assertTrue(findings['normal_debt_persists'])
        self.assertTrue(findings['owner_scoped_rest_queryable'])
        self.assertTrue(findings['repayable_via_current_topup_api_with_flag_off'])
        self.assertEqual(findings['wallet_after_flag_off_topup'], 40000)
        self.assertEqual(findings['remaining_debt'], 0)
        self.assertEqual(findings['repayment_allocations'], 1)
        self.assertEqual(findings['normal_debt_backed_order_blocked_before_topup'], 'UNPAID_ORDER_EXISTS')
        self.assertFalse(findings['negative_fixture_guard_allowed'])
        self.assertTrue(findings['unconditional_outstanding_debt_guard_with_flag_off'])
        self.assertFalse(findings['physical_testing_approved'])

    def test_source_manifest_is_deterministic_includes_dirty_untracked_source(self):
        one, two = self.base / 'task7b-manifest-one', self.base / 'task7b-manifest-two'
        for target in (one, two):
            result = self.run_tool('manifest', target)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((one / 'source-manifest.json').read_bytes(), (two / 'source-manifest.json').read_bytes())
        data = json.loads((one / 'source-manifest.json').read_text())
        entries = {(row['scope'], row['path']): row for row in data['files']}
        self.assertIn(('root', 'scripts/task7b_preflight.py'), entries)
        self.assertIn(('root', 'backend/app/services/debt_service.py'), entries)
        self.assertEqual(entries[('root', 'backend/app/services/debt_service.py')]['sha256'], prep.digest(ROOT / 'backend/app/services/debt_service.py'))
        self.assertFalse(any('.env' in row['path'] or '/build/' in row['path'] or row['path'].endswith(('.db', '.log', '.sqlite')) for row in data['files']))
        self.assertEqual(prep.digest(one / 'source-manifest.json'), (one / 'source-manifest.sha256').read_text().split()[0])

    def test_secret_and_generated_names_excluded(self):
        for name in ('.env', '.env.example', 'backend/credentials.json', 'config/service-account.json',
                     'backend/secrets.yaml', 'firmware/build/app.c', 'firmware/build_macos/file.c',
                     'data.sqlite', 'notes.log', 'sdkconfig', 'mobile/GeneratedPluginRegistrant.swift'):
            self.assertFalse(prep.source_allowed(name), name)
        self.assertTrue(prep.source_allowed('docs/fixtures/task7b-test-terms.txt'))
        self.assertTrue(prep.source_allowed('mobile/pubspec.lock'))

    def test_lost_response_predicate_never_invents_success_or_changes_review(self):
        identity = '36fdd3dc-4194-4ddb-afc6-134f9265198d'
        path = f'/api/v1/sessions/{identity}/session-final'
        rule = {'armed': True, 'path': path, 'kind': 'final', 'target_id': identity}
        body = json.dumps({'session_id': identity, 'ack_state': 'COMPLETED'}).encode()
        self.assertTrue(proxy.eligible(rule, 'POST', path, None, 200, body))
        for state in ('REVIEW_REQUIRED', 'AWAITING_EVENTS', 'RETRYABLE_FAILURE'):
            response = json.dumps({'session_id': identity, 'ack_state': state}).encode()
            self.assertFalse(proxy.eligible(rule, 'POST', path, None, 200, response))
        self.assertFalse(proxy.eligible(rule, 'POST', path, None, 500, body))
        self.assertFalse(proxy.eligible(rule, 'GET', path, None, 200, body))
        self.assertFalse(proxy.eligible(rule, 'POST', path, None, 200, b'[]'))
        topup = {'armed': True, 'kind': 'topup', 'path': '/topup', 'target_id': identity, 'idempotency_key': 'original-key'}
        response = json.dumps({'wallet': {'user_id': identity}, 'transaction': {'transaction_type': 'topup'}}).encode()
        self.assertTrue(proxy.eligible(topup, 'POST', '/topup', 'original-key', 200, response))
        self.assertFalse(proxy.eligible(topup, 'POST', '/topup', 'new-key', 200, response))

    def test_proxy_never_starts_without_explicit_execution_ack(self):
        args = SimpleNamespace(workspace=self.base, execute_approved=False)
        with patch.object(proxy, 'check_database', return_value={}), patch.object(proxy, 'HTTPConnection') as connection:
            with self.assertRaises(ValueError): proxy.serve(args)
            connection.assert_not_called()

    def test_evidence_snapshot_is_read_only(self):
        directory = self.fixture()
        from task7b_capture import backend_snapshot
        from uuid import UUID, uuid4
        user = json.loads((directory / 'private-credentials.json').read_text())['cases']['baseline']['user_id']
        before = prep.digest(directory / 'backend-test.sqlite')
        backend_snapshot(directory, uuid4(), UUID(user), directory / 'test-snapshot.json')
        self.assertEqual(before, prep.digest(directory / 'backend-test.sqlite'))
        snapshot = json.loads((directory / 'test-snapshot.json').read_text())
        self.assertEqual(snapshot['user_id'], user)
        self.assertEqual(len(snapshot['tables']['wallets']), 1)
        self.assertEqual(snapshot['tables']['ledger'], [])

    def test_snapshot_rejects_wrong_session_owner(self):
        directory = self.fixture()
        from task7b_capture import backend_snapshot
        from uuid import UUID, uuid4
        cases = json.loads((directory / 'private-credentials.json').read_text())['cases']
        marker = prep.check_database(directory)
        identity = uuid4()
        with closing(sqlite3.connect(directory / 'backend-test.sqlite')) as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute("INSERT INTO shopping_sessions(id,session_code,user_id,cabinet_id,status) VALUES(?,?,?,?,?)",
                (identity.hex, 'TEST-OWNER-CHECK', UUID(cases['full']['user_id']).hex, UUID(marker['cabinet_id']).hex, 'cancelled'))
            db.commit()
        before = prep.digest(directory / 'backend-test.sqlite')
        with self.assertRaises(ValueError):
            backend_snapshot(directory, identity, UUID(cases['baseline']['user_id']), directory / 'wrong-owner.json')
        self.assertFalse((directory / 'wrong-owner.json').exists())
        self.assertEqual(before, prep.digest(directory / 'backend-test.sqlite'))

    def test_test_document_is_byte_exact_utf8_and_clearly_nonlegal(self):
        body = prep.TERMS.read_bytes()
        self.assertIn('TEST ONLY', body.decode('utf-8'))
        self.assertIn('NOT LEGAL TERMS', body.decode('utf-8'))
        self.assertFalse(body.startswith(b'\xef\xbb\xbf'))
        self.assertNotIn(b'\r', body)
        self.assertNotIn(b'\0', body)
        self.assertEqual(body.decode('utf-8').encode('utf-8'), body)


if __name__ == '__main__': unittest.main()
