"""
backend_client.py
-----------------
HTTP client: sends the finalize-cart payload to the FastAPI backend.

Uses the standard `requests` library (pre-installed on most Pi OS images).
Switch to `httpx` if you need async support later.
"""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Config  ← update for your network
# ─────────────────────────────────────────────

DEFAULT_BASE_URL: str = "http://192.168.1.100:8000"   # FastAPI server IP
TIMEOUT_SECS: float = 10.0
RETRY_COUNT: int    = 2       # total extra attempts on network failure
RETRY_DELAY: float  = 1.5    # seconds between retries


class BackendClient:
    """
    Thin synchronous wrapper around the FastAPI REST endpoints.

    Keeps requests simple — no async overhead needed at the Pi edge layer.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        api_key: str = "",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"

    # ── Public API ────────────────────────────

    def finalize_cart(self, session_id: str, payload: dict[str, Any]) -> bool:
        """
        POST the final cart to:
            POST /orders/{session_id}/finalize-cart

        Retries up to RETRY_COUNT times on network error.

        Args:
            session_id : Active session ID returned by the backend at QR scan.
            payload    : dict produced by TempCart.to_payload(session_id).

        Returns:
            True  — 2xx response from backend.
            False — all retries exhausted or 4xx/5xx error.
        """
        url = f"{self._base_url}/orders/{session_id}/finalize-cart"
        item_count = len(payload.get("items", []))
        logger.info("POST %s | %d item(s)", url, item_count)

        for attempt in range(1 + RETRY_COUNT):
            try:
                import requests  # type: ignore[import]
                response = requests.post(
                    url,
                    json=payload,
                    headers=self._headers,
                    timeout=TIMEOUT_SECS,
                )
                if response.ok:
                    logger.info(
                        "Backend accepted cart | status=%d | attempt=%d",
                        response.status_code, attempt + 1,
                    )
                    return True
                else:
                    logger.error(
                        "Backend rejected cart | status=%d | body=%.200s",
                        response.status_code, response.text,
                    )
                    return False  # 4xx/5xx — no point retrying

            except ImportError:
                logger.error("requests library not installed. Run: pip install requests")
                return False

            except Exception as exc:  # noqa: BLE001  network error
                logger.warning(
                    "Network error (attempt %d/%d): %s",
                    attempt + 1, 1 + RETRY_COUNT, exc,
                )
                if attempt < RETRY_COUNT:
                    time.sleep(RETRY_DELAY)

        logger.error("All %d attempts failed for session %s", 1 + RETRY_COUNT, session_id)
        return False

    def ping(self) -> bool:
        """Check if the backend is reachable.  Useful at app startup."""
        try:
            import requests  # type: ignore[import]
            response = requests.get(
                f"{self._base_url}/health",
                timeout=5.0,
                headers=self._headers,
            )
            return response.ok
        except Exception as exc:
            logger.warning("Backend ping failed: %s", exc)
            return False
