from __future__ import annotations

from .models import SessionContext


class SessionContextStore:
    def __init__(self) -> None:
        self.current: SessionContext | None = None

    def start(self, session: SessionContext) -> SessionContext:
        self.current = session
        return session

    def clear(self) -> None:
        self.current = None

    def has_active(self) -> bool:
        return self.current is not None

    def mark_door_opened(self) -> None:
        if not self.current or self.current.door_opened_at is not None:
            return
        self.current.door_opened_at = self.current.last_activity_at

    def mark_door_closed(self) -> None:
        if not self.current:
            return
        self.current.door_closed_at = self.current.last_activity_at

    def mark_finalize_started(self) -> None:
        if not self.current:
            return
        self.current.finalize_started = True
        self.current.finalize_attempts += 1

    def mark_finalize_retry(self, next_attempt_at: float) -> None:
        if not self.current:
            return
        self.current.finalize_started = False
        self.current.next_finalize_attempt_at = next_attempt_at
