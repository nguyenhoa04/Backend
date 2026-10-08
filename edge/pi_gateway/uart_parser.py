from __future__ import annotations

import logging
import re

from models import UartMessage


logger = logging.getLogger(__name__)


def parse_uart_line(raw_line: str) -> UartMessage | None:
    line = raw_line.strip()
    if not line:
        return None

    upper = line.upper()

    if upper == "READY":
        return UartMessage(kind="ready", raw=line)

    if upper.startswith("WEIGHT:"):
        return _parse_weight(line)

    if _is_shelf_weight_line(upper):
        return _parse_weight(line)

    if upper in {"LOCK", "LOCKED"}:
        return UartMessage(kind="lock", raw=line, text="locked")

    if upper in {"UNLOCK", "UNLOCKED"}:
        return UartMessage(kind="lock", raw=line, text="unlocked")

    if upper.startswith("DOOR:"):
        state = line.split(":", 1)[1].strip().lower()
        if state in {"open", "opened"}:
            return UartMessage(kind="door", raw=line, text="open")
        if state in {"close", "closed"}:
            return UartMessage(kind="door", raw=line, text="closed")
        logger.warning("Malformed DOOR message: %s", line)
        return None

    if upper.startswith("SESSION:"):
        state = line.split(":", 1)[1].strip().lower()
        if state in {"started", "ended"}:
            return UartMessage(kind="session", raw=line, text=state)
        logger.warning("Malformed SESSION message: %s", line)
        return None

    if upper.startswith("LOCK_TAG:"):
        state = line.split(":", 1)[1].strip().upper()
        if state == "OPEN DOOR":
            return UartMessage(kind="door", raw=line, text="open")
        if state == "CLOSE DOOR":
            return UartMessage(kind="door", raw=line, text="closed")
        logger.warning("Malformed LOCK_TAG message: %s", line)
        return None

    if upper.startswith("LOCK:"):
        state = line.split(":", 1)[1].strip().lower()
        if state in {"opened", "failed", "locked", "unlocked"}:
            return UartMessage(kind="lock", raw=line, text=state)
        logger.warning("Malformed LOCK message: %s", line)
        return None

    if upper.startswith("RELAY:"):
        state = line.split(":", 1)[1].strip().lower()
        if state in {"on", "off", "locked", "unlocked"}:
            return UartMessage(kind="relay", raw=line, text=state)
        logger.warning("Malformed RELAY message: %s", line)
        return None

    if upper.startswith("ERROR:"):
        message = line.split(":", 1)[1].strip()
        return UartMessage(kind="error", raw=line, text=message)

    if upper.startswith("STATUS:"):
        payload = {}
        body = line.split(":", 1)[1].strip()
        for part in body.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            key, value = part.split("=", 1)
            payload[key.strip().lower()] = value.strip()
        return UartMessage(kind="status", raw=line, payload=payload)

    logger.warning("Unsupported UART line ignored: %s", line)
    return None


def _parse_weight(line: str) -> UartMessage | None:
    raw_value = line.split(":", 1)[1].strip()
    total_match = re.search(r"(?:^|;)TOTAL\s*=\s*(-?\d+(?:\.\d+)?)", raw_value, flags=re.IGNORECASE)
    if total_match:
        raw_value = total_match.group(1)
    else:
        raw_value = raw_value.rstrip("gG").strip()
    try:
        value = float(raw_value)
    except ValueError:
        logger.warning("Malformed WEIGHT message: %s", line)
        return None
    payload = {}
    metadata = dict(re.findall(r"(?:^|;)\s*(FINAL|SAMPLE_SEQ|AFTER_CLOSE)\s*=\s*(\d+)\s*(?=;|$)",
                               line.split(":", 1)[1], flags=re.IGNORECASE))
    metadata = {key.upper(): value for key, value in metadata.items()}
    if metadata.get("FINAL") == "1" and metadata.get("AFTER_CLOSE") == "1" and "SAMPLE_SEQ" in metadata:
        sequence = int(metadata["SAMPLE_SEQ"])
        if sequence <= 0xFFFFFFFF:
            payload.update(final_sample=True, sample_sequence=sequence)
    prefix = line.split(":", 1)[0].strip().upper()
    if prefix.startswith("SHELF_"):
        try:
            payload["shelf_id"] = int(prefix.removeprefix("SHELF_"))
        except ValueError:
            logger.warning("Malformed shelf identifier: %s", line)
            return None

    return UartMessage(kind="weight", raw=line, value=value, payload=payload)


def _is_shelf_weight_line(upper_line: str) -> bool:
    if not upper_line.startswith("SHELF_"):
        return False
    prefix, _, _ = upper_line.partition(":")
    suffix = prefix.removeprefix("SHELF_")
    return suffix.isdigit()
