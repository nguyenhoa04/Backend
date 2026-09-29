from __future__ import annotations

import logging

from .models import UartMessage


logger = logging.getLogger(__name__)

# "<PREFIX>:<state>" lines from the ESP32 and the states each one may carry.
STATE_MESSAGES: dict[str, tuple[str, frozenset[str]]] = {
    "DOOR": ("door", frozenset({"open", "closed"})),
    "LOCK": ("lock", frozenset({"opened", "failed", "locked", "unlocked"})),
    "RELAY": ("relay", frozenset({"on", "off", "locked", "unlocked"})),
}


def parse_uart_line(raw_line: str) -> UartMessage | None:
    line = raw_line.strip()
    if not line:
        return None

    if line.upper() == "READY":
        return UartMessage(kind="ready", raw=line)

    prefix, separator, body = line.partition(":")
    if not separator:
        logger.warning("Unsupported UART line ignored: %s", line)
        return None
    prefix = prefix.strip().upper()
    body = body.strip()

    if prefix == "WEIGHT":
        return _parse_weight(line, body)

    if prefix in STATE_MESSAGES:
        kind, allowed_states = STATE_MESSAGES[prefix]
        state = body.lower()
        if state in allowed_states:
            return UartMessage(kind=kind, raw=line, text=state)
        logger.warning("Malformed %s message: %s", prefix, line)
        return None

    if prefix == "ERROR":
        return UartMessage(kind="error", raw=line, text=body)

    if prefix == "STATUS":
        return UartMessage(kind="status", raw=line, payload=_parse_status(body))

    logger.warning("Unsupported UART line ignored: %s", line)
    return None


def _parse_weight(line: str, body: str) -> UartMessage | None:
    try:
        value = float(body.rstrip("gG").strip())
    except ValueError:
        logger.warning("Malformed WEIGHT message: %s", line)
        return None
    return UartMessage(kind="weight", raw=line, value=value)


def _parse_status(body: str) -> dict[str, str]:
    """Parse 'key=value;key=value' into a dict with lower-case keys."""
    payload: dict[str, str] = {}
    for part in body.split(";"):
        key, separator, value = part.partition("=")
        if separator and key.strip():
            payload[key.strip().lower()] = value.strip()
    return payload
