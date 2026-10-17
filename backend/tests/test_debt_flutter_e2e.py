"""Opt-in Flutter HTTP/WebSocket -> real Backend -> unchanged Pi integration.

The app is served only on a pre-bound loopback socket over a copied disposable
database. No test-only routes are installed, and hardware is never opened.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from threading import Thread
import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
import uvicorn

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import create_access_token
from app.models.debt import Debt, DebtStatus
from app.models.debt_repayment import DebtRepayment
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from main import app
from test_partial_settlement import partial_case
from test_session_finalization import checkout_case
from test_settlement_pi_compatibility import prepare, connect, release_safely
from test_wallet_balance_guard import copy_test_database
from edge.pi_gateway.tests.test_checkout import pipeline


@pytest.mark.skipif(os.environ.get("DEBT_RUN_FLUTTER_E2E") != "true",
                    reason="Opt-in live Flutter/Backend loopback test; run scripts/validate_debt_management.py --flutter")
def test_flutter_repositories_use_backend_settlement_and_unchanged_pi_ack(partial_case, pipeline, monkeypatch, tmp_path):
    c, p = partial_case, pipeline
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 20000)
    controller, final = prepare(p, c, 50000)
    backend, _ = connect(p, c)
    controller._backend = backend
    assert backend._send_queue_item(final)
    release_safely(controller)
    engine = copy_test_database(c["db_session"], tmp_path / "flutter-live.db")
    def database():
        with Session(engine) as db:
            yield db
    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = database
    server_socket = socket.socket()
    server_socket.bind(("127.0.0.1", 0))
    server_socket.listen(128)
    port = server_socket.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
    thread = Thread(target=server.run, kwargs={"sockets": [server_socket]}, daemon=True)
    output = Path(os.environ.get("DEBT_VALIDATION_OUTPUT_DIR", str(tmp_path)))
    try:
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started, "Loopback test server did not start"
        flutter = shutil.which("flutter")
        assert flutter, "Flutter executable is required for explicit live E2E validation"
        env = {**os.environ, "DEBT_E2E_URL": f"http://127.0.0.1:{port}",
               "DEBT_E2E_TOKEN": create_access_token(str(c["user"].id)),
               "DEBT_E2E_SESSION": str(c["session"].id),
               "DEBT_E2E_USER": str(c["user"].id), "DEBT_E2E_CABINET": c["cabinet"].cabinet_code}
        log_path = output / "flutter-live-backend.log"
        with log_path.open("w") as log:
            result = subprocess.run([flutter, "test", "--reporter", "expanded",
                "test/debt_live_backend_test.dart"], cwd=Path(__file__).parents[2] / "mobile",
                env=env, stdout=log, stderr=subprocess.STDOUT, timeout=180)
        assert result.returncode == 0, log_path.read_text()[-15000:]
        with Session(engine) as db:
            debt = db.scalar(select(Debt))
            assert debt.status == DebtStatus.PAID and debt.remaining_amount == 0
            assert db.get(Wallet, c["wallet"].id).balance == 40000
            assert len(list(db.scalars(select(WalletTransaction)))) == 3
            assert len(list(db.scalars(select(DebtRepayment)))) == 1
        (output / "flutter-live-backend-result.json").write_text(json.dumps({"exit_code": 0, "log": str(log_path)}))
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        server_socket.close()
        app.dependency_overrides[get_db] = previous
        engine.dispose()
        assert not thread.is_alive(), "Loopback test server failed to stop"
