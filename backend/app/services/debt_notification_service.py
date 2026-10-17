"""Transactional notification records; no push/email or pre-commit delivery."""
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.debt_reminder_event import DebtReminderEvent


@dataclass(frozen=True)
class DebtNotification:
    debt_id: UUID
    user_id: UUID
    milestone_day: int
    scheduled_for: datetime
    recorded_at: datetime
    remaining_amount: int


class NotificationRecorder(Protocol):
    """Implementations may write through db only; the job owns its commit.

    A future external sender needs its own durable delivery protocol. A network
    send inside this transaction cannot provide exactly-once delivery.
    """
    def record(self, db: Session, notification: DebtNotification) -> DebtReminderEvent | None: ...


class PersistentNotificationRecorder:
    CHANNEL = "application_log"

    def record(self, db: Session, notification: DebtNotification) -> DebtReminderEvent | None:
        key = f"elapsed-day:{notification.milestone_day}"
        event = db.scalar(select(DebtReminderEvent).where(
            DebtReminderEvent.debt_id == notification.debt_id,
            DebtReminderEvent.reminder_key == key,
            DebtReminderEvent.channel == self.CHANNEL,
        ))
        if event is not None and event.sent_at is not None:
            return None
        if event is None:
            event = DebtReminderEvent(
                debt_id=notification.debt_id, reminder_key=key, channel=self.CHANNEL,
                idempotency_key=f"debt-reminder:{notification.debt_id}:{notification.milestone_day}",
                scheduled_for=notification.scheduled_for,
            )
            db.add(event)
            db.flush()
        # For this local recorder, sent_at means the logical notification has
        # been durably recorded, not delivered to an external email/push service.
        event.sent_at = notification.recorded_at
        event.provider_message_id = f"local-notification:{event.id}"
        db.flush()
        return event
