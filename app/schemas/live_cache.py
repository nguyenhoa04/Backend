from typing import Any

from pydantic import BaseModel


class LiveCacheResponse(BaseModel):
    cache_hit: bool
    data: dict[str, Any] | None = None


class RedisHealthResponse(BaseModel):
    enabled: bool
    healthy: bool
    status: str
