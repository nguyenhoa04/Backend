"""Run actual Flutter auth HTTP against a fresh, disposable migrated demo DB.

Never connects to port 18000, operates hardware, or opens an operator database.
Run: .venv/bin/python scripts/test_academic_demo_flutter_http.py
"""
from pathlib import Path
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = Path(tempfile.mkdtemp(prefix='grab-and-go-academic-demo-http-test-', dir='/private/tmp'))
    path = folder / 'runtime.db'
    instance = uuid4()
    os.environ.update(DATABASE_URL=f'sqlite:///{path}', ACADEMIC_DEMO_MODE='true',
        RUNTIME_ENVIRONMENT='local_academic', ACADEMIC_DEMO_INSTANCE_ID=str(instance),
        AUTO_CREATE_TABLES='false', DEBT_SETTLEMENT_ENABLED='false', AUTO_PAY_ON_FINALIZE='false',
        MIN_WALLET_BALANCE_TO_UNLOCK='10000', DEBT_PROCESSING_JOB_ENABLED='false', REDIS_ENABLED='false',
        REGISTRATION_CONSENT_ENABLED='false', REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED='false')
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', '20261022_0021'], cwd=ROOT/'backend', check=True)
    sys.path.insert(0, str(ROOT/'backend'))
    from app.db.session import engine
    from app.models.academic_demo import AcademicDemoEnvironment
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        db.add(AcademicDemoEnvironment(id=1, instance_id=instance, database_path=str(path)))
        db.commit()
    from main import app
    @app.get('/api/v1/_test/academic-demo-contract')
    def marker():
        return {'test_only': True, 'finance_enabled': False, 'instance_id': str(instance)}
    import uvicorn
    with socket.socket() as bound:
        bound.bind(('127.0.0.1', 0))
        port = bound.getsockname()[1]
        assert port != 18000
        bound.listen(128)
        server = uvicorn.Server(uvicorn.Config(app, workers=1, log_level='warning'))
        thread = threading.Thread(target=lambda: server.run(sockets=[bound]), daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                if not thread.is_alive():
                    raise RuntimeError('Disposable Backend failed startup')
                time.sleep(.05)
            else:
                raise RuntimeError('Disposable Backend startup timeout')
            env = dict(os.environ, ACADEMIC_DEMO_E2E_URL=f'http://127.0.0.1:{port}',
                       ACADEMIC_DEMO_E2E_INSTANCE=str(instance))
            subprocess.run(['flutter', 'test', '--reporter', 'expanded', 'test/academic_demo_backend_contract_live_test.dart'],
                           cwd=ROOT/'mobile', env=env, check=True)
            with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                counts = {name: db.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in (
                    'users','academic_demo_acknowledgements','account_documents','account_consent_events',
                    'terms_documents','terms_consent_evidence','wallet_transactions','debts','shopping_sessions')}
                assert counts['users'] == 1 and counts['academic_demo_acknowledgements'] == 3
                assert not any(v for k,v in counts.items() if k not in ('users','academic_demo_acknowledgements'))
            print(json.dumps({'result': 'PASS', 'test_database': str(path), 'counts': counts}, indent=2))
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive(), 'Disposable server did not stop'
            engine.dispose()


if __name__ == '__main__':
    main()
