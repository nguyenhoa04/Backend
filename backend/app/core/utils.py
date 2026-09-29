from datetime import datetime, timezone
from uuid import uuid4

from app.core.exceptions import BusinessValidationError


MAX_PAGE_SIZE = 100


def validate_pagination(offset: int, limit: int) -> None:
    if offset < 0:
        raise BusinessValidationError("Offset must be greater than or equal to 0.")
    if limit < 1 or limit > MAX_PAGE_SIZE:
        raise BusinessValidationError(f"Limit must be between 1 and {MAX_PAGE_SIZE}.")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    """Treat naive datetimes (e.g. from SQLite) as UTC so they compare with aware ones."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def generate_code(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12].upper()}"
