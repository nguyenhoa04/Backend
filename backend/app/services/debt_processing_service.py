"""Daily, restartable debt maintenance. Never moves wallet/order money."""
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import logging

from sqlalchemy import select

from app.core.config import settings
from app.models.debt import Debt, DebtStatus
from app.services.debt_notification_service import (
    DebtNotification, NotificationRecorder, PersistentNotificationRecorder,
)
from app.services.transaction_lock import lock_row


logger = logging.getLogger(__name__)


def utc(value: datetime) -> datetime:
    # SQLite strips timezone information from the existing timestamptz model.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@dataclass
class DebtProcessingResult:
    enabled: bool = False
    dry_run: bool = False
    inspected: int = 0
    reminders: int = 0
    written_off: int = 0
    errors: int = 0


class DebtProcessingJob:
    def __init__(self, session_factory, *, config=None, recorder: NotificationRecorder | None = None):
        self.session_factory = session_factory
        self.config = config if config is not None else settings
        self.recorder = recorder if recorder is not None else PersistentNotificationRecorder()

    def run(self, *, now: datetime | None = None, dry_run: bool = False, batch_size: int = 100):
        result = DebtProcessingResult(dry_run=dry_run)
        if not (self.config.DEBT_SETTLEMENT_ENABLED and self.config.DEBT_PROCESSING_JOB_ENABLED):
            return result
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        result.enabled = True
        instant = utc(now if now is not None else datetime.now(timezone.utc))
        last_id = None
        while True:
            # Discovery uses a separate closed read transaction. Each actual
            # debt is refreshed under its lock in a new transaction below.
            with self.session_factory() as db:
                query = select(Debt.id).where(Debt.remaining_amount > 0,
                    Debt.status.in_((DebtStatus.OPEN, DebtStatus.PARTIALLY_PAID)),
                    Debt.written_off_at.is_(None)).order_by(Debt.id).limit(batch_size)
                if last_id is not None:
                    query = query.where(Debt.id > last_id)
                identities = list(db.scalars(query))
            if not identities:
                break
            last_id = identities[-1]
            for identity in identities:
                result.inspected += 1
                try:
                    with self.session_factory() as db:
                        with db.begin():
                            # Debt only: never acquire a wallet/order/session lock
                            # after this lock. Top-ups take wallet -> debts -> order
                            # and serialize against this refresh without a cycle.
                            debt = db.get(Debt, identity) if dry_run else lock_row(db, Debt, identity)
                            notices, written_off, messages = self._process(db, debt, instant, dry_run)
                    # Counters and application logs describe committed effects.
                    result.reminders += notices
                    result.written_off += written_off
                    if not dry_run:
                        for message in messages:
                            self._log_committed(message)
                except Exception:
                    result.errors += 1
                    logger.exception("DEBT_PROCESSING_FAILED debt_id=%s", identity)
        logger.info("DEBT_PROCESSING_RESULT %s", json.dumps(asdict(result), sort_keys=True))
        return result

    def _process(self, db, debt, now, dry_run):
        if (debt is None or debt.remaining_amount <= 0
                or debt.status not in (DebtStatus.OPEN, DebtStatus.PARTIALLY_PAID)
                or debt.written_off_at is not None):
            return 0, 0, []
        anchor = utc(debt.due_at if debt.due_at is not None else debt.created_at)
        cutoff = anchor + timedelta(days=self.config.DEBT_WRITE_OFF_DAYS)
        # Existing explicit schedules may postpone write-off, never shorten the
        # approved complete-day interval or overwrite the actual audit instant.
        if debt.write_off_at is not None:
            cutoff = max(cutoff, utc(debt.write_off_at))
        if now >= cutoff:
            if not dry_run:
                debt.status = DebtStatus.WRITTEN_OFF
                debt.written_off_at = now
                db.flush()
            return 0, 1, [{"event": "debt_written_off", "debt_id": str(debt.id),
                "remaining_amount": debt.remaining_amount, "written_off_at": now.isoformat()}]
        count, messages = 0, []
        for day in sorted(set(self.config.DEBT_REMINDER_DAYS)):
            scheduled = anchor + timedelta(days=day)
            if scheduled > now:
                continue
            notice = DebtNotification(debt.id, debt.user_id, day, scheduled, now, debt.remaining_amount)
            if dry_run:
                from app.models.debt_reminder_event import DebtReminderEvent
                recorded = db.scalar(select(DebtReminderEvent.id).where(
                    DebtReminderEvent.debt_id == debt.id,
                    DebtReminderEvent.reminder_key == f"elapsed-day:{day}",
                    DebtReminderEvent.channel == PersistentNotificationRecorder.CHANNEL,
                    DebtReminderEvent.sent_at.is_not(None)))
                if recorded is not None:
                    continue
                event_id = None
            else:
                event = self.recorder.record(db, notice)
                if event is None:
                    continue
                event_id = str(event.id)
            count += 1
            messages.append({"event": "debt_reminder_recorded", "notification_id": event_id,
                "debt_id": str(debt.id), "user_id": str(debt.user_id), "milestone_day": day,
                "scheduled_for": scheduled.isoformat(), "recorded_at": now.isoformat(),
                "remaining_amount": debt.remaining_amount, "currency": "VND"})
        return count, 0, messages

    @staticmethod
    def _log_committed(message):
        # Persistent records are the source of truth. Logging failures after
        # commit must neither roll back nor re-send a logical notification.
        try:
            logger.info("DEBT_NOTIFICATION %s", json.dumps(message, sort_keys=True))
        except Exception:
            pass
