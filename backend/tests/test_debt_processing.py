"""Daily processing uses private databases and never moves historical money."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, settings
from app.db.base import Base
from app.models.debt import Debt, DebtStatus
from app.models.debt_reminder_event import DebtReminderEvent
from app.models.debt_repayment import DebtRepayment
from app.models.order import Order, OrderPaymentStatus, OrderStatus
from app.models.user import User
from app.models.wallet import Wallet
from app.models.wallet_transaction import WalletTransaction
from app.services.debt_notification_service import PersistentNotificationRecorder
from app.services.debt_processing_service import DebtProcessingJob, utc
from app.services.wallet_service import WalletService


ANCHOR = datetime(2026, 10, 1, 2, 0, tzinfo=timezone.utc)  # 09:00 Vietnam


def config(**values):
    return Settings(_env_file=None, DEBT_SETTLEMENT_ENABLED=True,
                    DEBT_PROCESSING_JOB_ENABLED=True, **values)


@pytest.fixture
def processing_case(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    engine = create_engine(f"sqlite:///{tmp_path / 'processing.db'}",
                          connect_args={"check_same_thread": False, "timeout": 15})
    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions.begin() as db:
        user = User(email=f"{uuid4().hex}@example.com", full_name="Job test", password_hash="test")
        db.add(user)
        db.flush()
        wallet = Wallet(user_id=user.id, balance=Decimal(0), currency="VND")
        db.add(wallet)
        db.flush()
        order = Order(order_code=uuid4().hex, user_id=user.id, wallet_id=wallet.id,
                      status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.UNPAID,
                      subtotal_amount=10000, final_amount=10000)
        db.add(order)
        db.flush()
        debt = Debt(user_id=user.id, order_id=order.id, original_amount=10000,
                    remaining_amount=10000, status=DebtStatus.OPEN, created_at=ANCHOR)
        db.add(debt)
        db.flush()
        case = dict(engine=engine, sessions=sessions, debt_id=debt.id, user_id=user.id,
                    wallet_id=wallet.id, order_id=order.id)
    yield case
    engine.dispose()


def financial_snapshot(case):
    with case["sessions"]() as db:
        return {model.__tablename__: db.execute(select(model.__table__).order_by(model.id)).all()
                for model in (Wallet, WalletTransaction, Order, DebtRepayment)}


@pytest.mark.parametrize("elapsed,reminders,written_off", [
    (timedelta(days=1) - timedelta(microseconds=1), 0, 0),
    (timedelta(days=1), 1, 0), (timedelta(days=3), 2, 0),
    (timedelta(days=7), 3, 0), (timedelta(days=29, hours=23), 3, 0),
    (timedelta(days=30), 0, 1), (timedelta(days=40), 0, 1),
])
def test_complete_day_boundaries_catchup_and_writeoff_priority(processing_case, elapsed, reminders, written_off):
    c = processing_case
    before = financial_snapshot(c)
    job = DebtProcessingJob(c["sessions"], config=config())
    result = job.run(now=ANCHOR + elapsed)
    assert (result.reminders, result.written_off, result.errors) == (reminders, written_off, 0)
    assert financial_snapshot(c) == before
    with c["sessions"]() as db:
        rows = list(db.scalars(select(DebtReminderEvent)))
        assert len(rows) == reminders
        assert all(row.sent_at and row.provider_message_id for row in rows)
        debt = db.get(Debt, c["debt_id"])
        assert debt.original_amount == debt.remaining_amount == 10000
        assert debt.due_at is None and debt.write_off_at is None  # no date backfill
        if written_off:
            assert debt.status == DebtStatus.WRITTEN_OFF
            assert utc(debt.written_off_at) == ANCHOR + elapsed
    rerun = job.run(now=ANCHOR + elapsed)
    assert rerun.reminders == rerun.written_off == rerun.errors == 0


def test_due_at_overrides_creation_and_offsets_are_elapsed_utc_not_local_midnight(processing_case):
    c = processing_case
    due = ANCHOR + timedelta(days=10)
    with c["sessions"].begin() as db:
        db.get(Debt, c["debt_id"]).due_at = due
    job = DebtProcessingJob(c["sessions"], config=config())
    # Moving past a local midnight does not complete the next 24-hour period.
    vietnam = timezone(timedelta(hours=7))
    assert job.run(now=(due + timedelta(hours=23)).astimezone(vietnam)).reminders == 0
    assert job.run(now=(due + timedelta(days=1)).astimezone(vietnam)).reminders == 1
    assert job.run(now=due + timedelta(days=29)).written_off == 0
    assert job.run(now=due + timedelta(days=30)).written_off == 1
    with c["sessions"]() as db:
        first = db.scalar(select(DebtReminderEvent).where(DebtReminderEvent.reminder_key == "elapsed-day:1"))
        assert utc(first.scheduled_for) == due + timedelta(days=1)


@pytest.mark.parametrize("scheduled_days", [5, 45])
def test_existing_writeoff_schedule_may_delay_but_never_shorten_30_complete_days(processing_case, scheduled_days):
    c = processing_case
    with c["sessions"].begin() as db:
        db.get(Debt, c["debt_id"]).write_off_at = ANCHOR + timedelta(days=scheduled_days)
    job = DebtProcessingJob(c["sessions"], config=config())
    expected = max(30, scheduled_days)
    assert job.run(now=ANCHOR + timedelta(days=expected) - timedelta(microseconds=1)).written_off == 0
    assert job.run(now=ANCHOR + timedelta(days=expected)).written_off == 1
    with c["sessions"]() as db:
        assert utc(db.get(Debt, c["debt_id"]).write_off_at) == ANCHOR + timedelta(days=scheduled_days)


def test_configurable_milestones_and_writeoff_interval(processing_case):
    c = processing_case
    job = DebtProcessingJob(c["sessions"], config=config(DEBT_REMINDER_DAYS=[2, 5, 5], DEBT_WRITE_OFF_DAYS=60))
    assert job.run(now=ANCHOR + timedelta(days=40)).reminders == 2
    assert job.run(now=ANCHOR + timedelta(days=59)).written_off == 0
    assert job.run(now=ANCHOR + timedelta(days=60)).written_off == 1


@pytest.mark.parametrize("settlement,job_enabled", [(False, False), (False, True), (True, False)])
def test_each_disabled_gate_prevents_any_database_access(settlement, job_enabled):
    def unexpected_connection():
        raise AssertionError("Disabled job connected to a database")
    cfg = config()
    cfg.DEBT_SETTLEMENT_ENABLED = settlement
    cfg.DEBT_PROCESSING_JOB_ENABLED = job_enabled
    result = DebtProcessingJob(unexpected_connection, config=cfg).run()
    assert not result.enabled and result.inspected == 0
    defaults = Settings(_env_file=None)
    assert not defaults.DEBT_SETTLEMENT_ENABLED and not defaults.DEBT_PROCESSING_JOB_ENABLED


def test_dryrun_is_read_only_and_previews_only_new_logical_notifications(processing_case):
    c = processing_case
    job = DebtProcessingJob(c["sessions"], config=config())
    preview = job.run(now=ANCHOR + timedelta(days=7), dry_run=True)
    assert preview.reminders == 3 and preview.dry_run
    with c["sessions"]() as db:
        assert list(db.scalars(select(DebtReminderEvent))) == []
    assert job.run(now=ANCHOR + timedelta(days=7)).reminders == 3
    assert job.run(now=ANCHOR + timedelta(days=7), dry_run=True).reminders == 0
    assert job.run(now=ANCHOR + timedelta(days=30), dry_run=True).written_off == 1
    with c["sessions"]() as db:
        assert db.get(Debt, c["debt_id"]).status == DebtStatus.OPEN


def test_reserved_notification_is_completed_once_and_history_is_preserved(processing_case, caplog):
    c = processing_case
    with c["sessions"].begin() as db:
        pending = DebtReminderEvent(debt_id=c["debt_id"], reminder_key="elapsed-day:1",
            channel="application_log", idempotency_key=f"debt-reminder:{c['debt_id']}:1",
            scheduled_for=ANCHOR + timedelta(days=1))
        db.add(pending)
        db.flush()
        pending_id = pending.id
    caplog.set_level("INFO")
    job = DebtProcessingJob(c["sessions"], config=config())
    assert job.run(now=ANCHOR + timedelta(days=7)).reminders == 3
    assert job.run(now=ANCHOR + timedelta(days=8)).reminders == 0
    with c["sessions"]() as db:
        assert db.get(DebtReminderEvent, pending_id).sent_at is not None
        before = db.execute(select(DebtReminderEvent.__table__).order_by(DebtReminderEvent.id)).all()
    assert job.run(now=ANCHOR + timedelta(days=30)).written_off == 1
    assert job.run(now=ANCHOR + timedelta(days=60)).written_off == 0
    with c["sessions"]() as db:
        assert db.execute(select(DebtReminderEvent.__table__).order_by(DebtReminderEvent.id)).all() == before
        assert utc(db.get(Debt, c["debt_id"]).written_off_at) == ANCHOR + timedelta(days=30)
    assert len([row for row in caplog.records if row.message.startswith("DEBT_NOTIFICATION")]) == 4


def test_failed_recorder_rolls_back_all_milestones_for_that_debt(processing_case, caplog):
    c = processing_case
    class FailingRecorder(PersistentNotificationRecorder):
        def record(self, db, notice):
            event = super().record(db, notice)
            if notice.milestone_day == 3:
                raise RuntimeError("crash while recording")
            return event
    job = DebtProcessingJob(c["sessions"], config=config(), recorder=FailingRecorder())
    result = job.run(now=ANCHOR + timedelta(days=7))
    assert result.errors == 1 and result.reminders == 0
    with c["sessions"]() as db:
        assert list(db.scalars(select(DebtReminderEvent))) == []
    assert not any(row.message.startswith("DEBT_NOTIFICATION") for row in caplog.records)
    assert DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=7)).reminders == 3


def test_failure_before_commit_rolls_back_writeoff(processing_case):
    c = processing_case
    class FailingSession(Session):
        pass
    @event.listens_for(FailingSession, "before_commit")
    def unavailable(_):
        raise RuntimeError("database unavailable before commit")
    sessions = sessionmaker(c["engine"], class_=FailingSession)
    result = DebtProcessingJob(sessions, config=config()).run(now=ANCHOR + timedelta(days=30))
    assert result.errors == 1 and result.written_off == 0
    with c["sessions"]() as db:
        debt = db.get(Debt, c["debt_id"])
        assert debt.status == DebtStatus.OPEN and debt.written_off_at is None
    assert DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=30)).written_off == 1


def test_crash_after_commit_recovers_without_duplicate_notifications(processing_case, monkeypatch):
    c = processing_case
    job = DebtProcessingJob(c["sessions"], config=config())
    def crash(_):
        raise SystemExit("process lost after commit")
    monkeypatch.setattr(job, "_log_committed", crash)
    with pytest.raises(SystemExit):
        job.run(now=ANCHOR + timedelta(days=7))
    rerun = DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=7))
    assert rerun.errors == rerun.reminders == 0
    with c["sessions"]() as db:
        assert len(list(db.scalars(select(DebtReminderEvent)))) == 3


def simultaneous_jobs(c):
    barrier = Barrier(2)
    def process(_):
        barrier.wait(timeout=15)
        return DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=7))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(process, range(2)))
    assert sum(row.reminders for row in results) == 3
    assert sum(row.errors for row in results) == 0
    with c["sessions"]() as db:
        assert len(list(db.scalars(select(DebtReminderEvent)))) == 3


def simultaneous_writeoff_topup(c):
    barrier = Barrier(2)
    def process():
        barrier.wait(timeout=15)
        result = DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=30))
        assert result.errors == 0
    def topup():
        with c["sessions"]() as db:
            barrier.wait(timeout=15)
            WalletService(db).topup_wallet(c["user_id"], Decimal(5000), idempotency_key="race-topup")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(process), pool.submit(topup)]
        for future in futures:
            future.result(timeout=30)
    with c["sessions"]() as db:
        debt = db.get(Debt, c["debt_id"])
        assert debt.remaining_amount == 5000 and debt.written_off_at is not None
        written = debt.written_off_at
        assert debt.status in {DebtStatus.WRITTEN_OFF, DebtStatus.PARTIALLY_PAID}
        assert db.get(Wallet, c["wallet_id"]).balance == 0
        assert WalletService(db).reconcile_wallet(c["wallet_id"]).mismatch_count == 0
        WalletService(db).topup_wallet(c["user_id"], Decimal(5000), idempotency_key="finish-writtenoff")
    result = DebtProcessingJob(c["sessions"], config=config()).run(now=ANCHOR + timedelta(days=60))
    assert result.reminders == result.written_off == result.errors == 0
    with c["sessions"]() as db:
        debt = db.get(Debt, c["debt_id"])
        assert debt.status == DebtStatus.PAID and debt.remaining_amount == 0
        assert debt.written_off_at == written
        assert db.get(Order, c["order_id"]).payment_status == OrderPaymentStatus.PAID
        assert len(list(db.scalars(select(DebtRepayment)))) == 2


def test_sqlite_jobs_and_writeoff_topup_races(processing_case):
    simultaneous_jobs(processing_case)
    simultaneous_writeoff_topup(processing_case)


def test_recovered_writtenoff_partial_debt_is_not_reminded_or_writtenoff_again(processing_case):
    c = processing_case
    job = DebtProcessingJob(c["sessions"], config=config())
    assert job.run(now=ANCHOR + timedelta(days=30)).written_off == 1
    with c["sessions"]() as db:
        WalletService(db).topup_wallet(c["user_id"], Decimal(5000), idempotency_key="partial-recovery")
    assert job.run(now=ANCHOR + timedelta(days=90)).inspected == 0
    with c["sessions"]() as db:
        debt = db.get(Debt, c["debt_id"])
        assert debt.status == DebtStatus.PARTIALLY_PAID and debt.remaining_amount == 5000
        assert utc(debt.written_off_at) == ANCHOR + timedelta(days=30)


def test_one_shot_cli_preview_commit_and_replay_use_only_explicit_disposable_database(processing_case):
    c = processing_case
    with c["sessions"].begin() as db:
        db.get(Debt, c["debt_id"]).created_at = datetime.now(timezone.utc) - timedelta(days=8)
    env = {**os.environ, "DATABASE_URL": str(c["engine"].url), "AUTO_CREATE_TABLES": "false",
           "DEBT_SETTLEMENT_ENABLED": "true", "DEBT_PROCESSING_JOB_ENABLED": "true",
           "DEBT_REMINDER_DAYS": "[1,3,7]", "DEBT_WRITE_OFF_DAYS": "30", "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, "-B", "-m", "app.cli.debt_daily"]
    def invoke(*args):
        result = subprocess.run([*command, *args], env=env, cwd=Path(__file__).parents[1],
                                capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert invoke("--dry-run")["reminders"] == 3
    with c["sessions"]() as db:
        assert list(db.scalars(select(DebtReminderEvent))) == []
    assert invoke()["reminders"] == 3
    assert invoke()["reminders"] == 0
    with c["sessions"]() as db:
        assert len(list(db.scalars(select(DebtReminderEvent)))) == 3


def test_batch_progress_does_not_skip_or_duplicate_debts(processing_case):
    c = processing_case
    with c["sessions"].begin() as db:
        for _ in range(4):
            order = Order(order_code=uuid4().hex, user_id=c["user_id"], status=OrderStatus.CONFIRMED,
                          payment_status=OrderPaymentStatus.UNPAID, final_amount=1000)
            db.add(order)
            db.flush()
            db.add(Debt(user_id=c["user_id"], order_id=order.id, original_amount=1000,
                        remaining_amount=1000, status=DebtStatus.OPEN, created_at=ANCHOR))
    job = DebtProcessingJob(c["sessions"], config=config())
    result = job.run(now=ANCHOR + timedelta(days=7), batch_size=2)
    assert result.inspected == 5 and result.reminders == 15 and result.errors == 0
    result = job.run(now=ANCHOR + timedelta(days=30), batch_size=2)
    assert result.inspected == result.written_off == 5 and result.errors == 0
    assert job.run(now=ANCHOR + timedelta(days=60), batch_size=2).inspected == 0


@contextmanager
def postgres_case(case):
    url = os.environ.get("DEBT_PROCESSING_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires an explicitly supplied disposable PostgreSQL database")
    parsed = make_url(url)
    assert parsed.get_backend_name() == "postgresql" and parsed.database.startswith("debt_processing_test_")
    root = create_engine(url)
    try:
        assert not inspect(root).get_table_names(), "Disposable database with no public tables only"
        namespace = "processing_" + uuid4().hex
        with root.begin() as db:
            db.exec_driver_sql(f'CREATE SCHEMA "{namespace}"')
        engine = root.execution_options(schema_translate_map={None: namespace})
        Base.metadata.create_all(engine)
        with case["sessions"]() as source, engine.begin() as destination:
            for table in Base.metadata.sorted_tables:
                if table.name in {"terms_documents", "terms_policy_state", "terms_consent_evidence"}:
                    continue
                rows = [dict(row) for row in source.execute(select(table)).mappings()]
                if rows:
                    destination.execute(table.insert(), rows)
            from terms_fixtures import copy_verified_terms
            copy_verified_terms(source, destination)
        yield {**case, "engine": engine, "sessions": sessionmaker(engine, expire_on_commit=False)}
    finally:
        root.dispose()


def test_postgresql_job_deduplication_and_topup_writeoff_races(processing_case):
    with postgres_case(processing_case) as case:
        simultaneous_jobs(case)
        simultaneous_writeoff_topup(case)
