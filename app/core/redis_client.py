import json
import logging
from functools import lru_cache
from typing import Any

try:
    from redis import Redis
    from redis.exceptions import RedisError
except ModuleNotFoundError:  # pragma: no cover - exercised by environments without optional redis dependency
    Redis = None  # type: ignore[assignment]

    class RedisError(Exception):
        pass

from app.core.config import settings


logger = logging.getLogger(__name__)


@lru_cache
def get_redis_client():
    if not settings.REDIS_ENABLED:
        return None
    if Redis is None:
        logger.warning("Redis is enabled but the redis package is not installed.")
        return None
    return Redis.from_url(
        settings.REDIS_URL,
        socket_connect_timeout=settings.REDIS_CONNECT_TIMEOUT_SECONDS,
        socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
        decode_responses=True,
    )


def redis_ping() -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        return bool(client.ping())
    except RedisError as exc:
        logger.warning("Redis ping failed: %s", exc)
        return False


def redis_set_json(key: str, value: dict[str, Any], *, ttl_seconds: int) -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        client.set(key, json.dumps(value, sort_keys=True, default=str, separators=(",", ":")), ex=ttl_seconds)
        return True
    except RedisError as exc:
        logger.warning("Redis set failed | key=%s | error=%s", key, exc)
        return False


def redis_get_json(key: str) -> dict[str, Any] | None:
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
    except RedisError as exc:
        logger.warning("Redis get failed | key=%s | error=%s", key, exc)
        return None
    if not raw:
        return None
    try:
        decoded = json.loads(raw)
    except ValueError:
        logger.warning("Redis key does not contain JSON object | key=%s", key)
        return None
    return decoded if isinstance(decoded, dict) else None
