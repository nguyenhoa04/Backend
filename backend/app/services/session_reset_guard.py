"""One durable fence shared by all session-bound writers. Never commits."""
from sqlalchemy import select

from app.core.exceptions import UnlockValidationError, NotFoundError
from app.models.session_reset import SessionReset
from app.models.shopping_session import ShoppingSession
from app.services.transaction_lock import lock_row


def ensure_session_not_reset(db, session_id, *, lock=True):
    session = lock_row(db, ShoppingSession, session_id) if lock else db.get(ShoppingSession, session_id)
    reset = db.scalar(select(SessionReset).where(SessionReset.session_id == session_id))
    if reset is not None:
        raise UnlockValidationError("SESSION_RESET", "Phiên đã bị hủy hoặc đang chờ đặt lại; không nhận sự kiện cũ.",
                                    409, operation_id=str(reset.id), reset_state=reset.state)
    if session is None:
        raise NotFoundError("Shopping session not found.")
    return session
