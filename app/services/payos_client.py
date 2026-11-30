from payos import PayOS

from app.core.config import settings
from app.core.exceptions import PayosNotConfiguredError

SANDBOX_BASE_URL = "http://127.0.0.1:8787"


def build_payos_client() -> PayOS:
    if not settings.PAYOS_CLIENT_ID or not settings.PAYOS_API_KEY or not settings.PAYOS_CHECKSUM_KEY:
        raise PayosNotConfiguredError(
            "PayOS client ID, API key, and checksum key must be configured."
        )
    base_url = settings.PAYOS_BASE_URL or (SANDBOX_BASE_URL if settings.PAYOS_SANDBOX else None)
    return PayOS(
        client_id=settings.PAYOS_CLIENT_ID,
        api_key=settings.PAYOS_API_KEY,
        checksum_key=settings.PAYOS_CHECKSUM_KEY,
        base_url=base_url,
    )


def payos_partner_headers() -> dict[str, str] | None:
    if not settings.PAYOS_PARTNER_CODE:
        return None
    return {"x-partner-code": settings.PAYOS_PARTNER_CODE}
