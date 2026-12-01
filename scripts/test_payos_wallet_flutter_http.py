"""Flutter HTTP contract against two loopback servers and a disposable database.

No operator database, credentials, public webhook, bank or hardware is used.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    protected = (".env", "backend/.env", "smart_vending_demo.db", "backend/smart_vending_demo.db", "edge/pi_gateway/pi_gateway_queue.db")
    def hashes():
        return {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in protected if (ROOT/p).exists()}
    before = hashes()
    with tempfile.TemporaryDirectory(prefix="payos-wallet-http-") as temporary:
        database = Path(temporary) / "funding-test.db"
        os.environ.update(DATABASE_URL=f"sqlite:///{database}", ACADEMIC_DEMO_MODE="false",
            RUNTIME_ENVIRONMENT="production", AUTO_CREATE_TABLES="false", AUTO_PAY_ON_FINALIZE="true",
            DEBT_SETTLEMENT_ENABLED="false", DEBT_PROCESSING_JOB_ENABLED="false", REDIS_ENABLED="false",
            REGISTRATION_CONSENT_ENABLED="false", REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED="false",
            MOCK_WALLET_TOPUP_ENABLED="false", SECRET_KEY="isolated-payOS-wallet-contract-test-only",
            PAYOS_ENABLED="true", PAYOS_SANDBOX="true", PAYOS_CLIENT_ID="sandbox-client",
            PAYOS_API_KEY="sandbox-api-key", PAYOS_CHECKSUM_KEY="sandbox-checksum-key", PAYOS_PARTNER_CODE="",
            PAYOS_BASE_URL="http://127.0.0.1:8787", PAYOS_RETURN_URL="http://127.0.0.1/return",
            PAYOS_CANCEL_URL="http://127.0.0.1/cancel")
        sys.path.insert(0, str(ROOT / "backend"))
        from app.core.config import settings
        from app.core.security import create_access_token
        from app.db.base import Base
        from app.db.session import engine
        from app.models.user import User
        from app.models.wallet import Wallet
        from app.models.wallet_transaction import WalletTransaction
        from app.models.payos_topup import PayosTopup
        from app.services.payos_sandbox import start_sandbox
        from sqlalchemy.orm import Session
        from sqlalchemy import select
        from main import app
        import uvicorn

        # Only this fresh disposable schema is created. Migrations are covered
        # separately by the normal test suite; none run on the operator's DB.
        Base.metadata.create_all(engine)
        with Session(engine, expire_on_commit=False) as db:
            user = User(email="wallet-http-contract@example.com", full_name="TEST ONLY", password_hash="NOT_A_LOGIN_PASSWORD")
            db.add(user); db.flush()
            wallet = Wallet(user_id=user.id, currency="VND")
            db.add(wallet); db.commit()
            user_id, wallet_id = user.id, wallet.id
        instance = str(uuid4())
        @app.get("/api/v1/_test/wallet-funding")
        def marker():
            return {"test_only": True, "instance": instance}

        sandbox = start_sandbox()
        settings.PAYOS_BASE_URL = sandbox.base_url
        try:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
                assert port != 18000
                listener.listen(128)
                server = uvicorn.Server(uvicorn.Config(app, workers=1, log_level="warning", access_log=False))
                thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
                thread.start()
                try:
                    deadline = time.monotonic() + 10
                    while not server.started:
                        if not thread.is_alive() or time.monotonic() > deadline:
                            raise RuntimeError("Isolated funding Backend did not start")
                        time.sleep(.02)
                    env = dict(os.environ, PAYOS_TOPUP_E2E_URL=f"http://127.0.0.1:{port}",
                        PAYOS_TOPUP_E2E_SANDBOX=sandbox.base_url, PAYOS_TOPUP_E2E_USER=str(user_id),
                        PAYOS_TOPUP_E2E_TOKEN=create_access_token(str(user_id)), PAYOS_TOPUP_E2E_INSTANCE=instance)
                    with (output / "flutter-funding-http.log").open("w") as log:
                        result = subprocess.run(["flutter", "test", "--no-pub", "--reporter", "expanded",
                            "test/payos_wallet_topup_http_test.dart"], cwd=ROOT/"mobile", env=env,
                            stdout=log, stderr=subprocess.STDOUT)
                    assert result.returncode == 0, "See flutter-funding-http.log"
                    with Session(engine) as db:
                        movements = list(db.scalars(select(WalletTransaction)))
                        topups = list(db.scalars(select(PayosTopup)))
                        assert len(movements) == len(topups) == 1
                        assert topups[0].credited and topups[0].wallet_transaction_id == movements[0].id
                        assert db.get(Wallet, wallet_id).balance == 100000
                        assert movements[0].metadata_json["source"] == "payos_topup"
                    assert before == hashes(), "Operator files changed during contract test"
                    summary = {"result": "PASS", "created_at_utc": datetime.now(timezone.utc).isoformat(),
                        "mode": "Flutter HTTP + real SDK + local bank simulator; disposable SQLite",
                        "wallet_balance": 100000, "topup_rows": 1, "credit_rows": 1,
                        "operator_files_unchanged": True}
                    (output / "flutter-funding-http-summary.json").write_text(json.dumps(summary, indent=2)+"\n")
                    print(json.dumps(summary))
                finally:
                    server.should_exit = True
                    thread.join(timeout=10)
                    assert not thread.is_alive(), "Test Backend did not stop"
        finally:
            sandbox.close()
            engine.dispose()


if __name__ == "__main__":
    main()
