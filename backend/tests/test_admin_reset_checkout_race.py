from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
import sqlite3

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.exceptions import ConflictError, UnlockValidationError
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.order import Order
from app.models.debt import Debt
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.models.session_reset import SessionReset
from app.schemas.session_finalization import SessionFinalRequest
from app.schemas.session_reset import ResetSessionRequest
from app.services.session_finalization_service import SessionFinalizationService
from app.services.session_reset_service import SessionResetService
from test_session_finalization import checkout_case


def test_reset_and_verified_checkout_have_exactly_one_winner(checkout_case, tmp_path, monkeypatch):
    c = checkout_case; monkeypatch.setattr(settings, 'AUTO_PAY_ON_FINALIZE', True)
    monkeypatch.setattr(settings, 'DEBT_SETTLEMENT_ENABLED', False)
    assert c['product']().status_code == 201
    c['close']()
    c['db_session'].add(DeviceTelemetryRaw(cabinet_id=c['cabinet'].id, session_id=c['session'].id,
        sensor_type='hardware_status', occurred_at_device=datetime.now(timezone.utc),
        received_at_backend=datetime.now(timezone.utc), payload_json={'door_state':'closed','lock_state':'locked','is_online':True}))
    c['db_session'].commit()
    path = tmp_path/'reset-checkout-race.db'
    with sqlite3.connect(path) as target: c['db_session'].connection().connection.driver_connection.backup(target)
    engine = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread':False, 'timeout':10})
    sid, wallet_id = c['session'].id, c['wallet'].id
    def reset():
        with Session(engine) as db:
            try:
                SessionResetService(db).request(sid, uuid4(), ResetSessionRequest(reason='TEST ONLY reset race', confirm_session_code=c['session'].session_code))
                return 'reset_won'
            except UnlockValidationError as error:
                assert error.code == 'RESET_FINANCIAL_RECORDS'
                return 'reset_blocked'
    def checkout():
        with Session(engine) as db:
            try:
                assert SessionFinalizationService(db).process(sid, SessionFinalRequest(**c['body']()))['ack_state'] == 'COMPLETED'
                return 'checkout_won'
            except UnlockValidationError as error:
                assert error.code == 'SESSION_RESET'
                return 'checkout_blocked'
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(reset), pool.submit(checkout)]
        outcomes = {task.result(timeout=15) for task in tasks}
    with Session(engine) as db:
        if 'reset_won' in outcomes:
            assert outcomes == {'reset_won','checkout_blocked'}
            assert db.scalar(select(func.count()).select_from(Order)) == 0
            assert db.scalar(select(func.count()).select_from(WalletTransaction)) == 0
            assert db.get(Wallet, wallet_id).balance == Decimal('100000')
        else:
            assert outcomes == {'checkout_won','reset_blocked'}
            assert db.scalar(select(func.count()).select_from(Order)) == 1
            assert db.scalar(select(func.count()).select_from(WalletTransaction)) == 1
            assert db.scalar(select(func.count()).select_from(SessionReset)) == 0
            assert db.get(Wallet, wallet_id).balance == Decimal('88000')
        assert db.scalar(select(func.count()).select_from(Debt)) == 0
    engine.dispose()
