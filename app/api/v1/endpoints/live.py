from uuid import UUID

from fastapi import APIRouter

from app.api.deps import CurrentAdminOrOperatorUserDep
from app.schemas.live_cache import LiveCacheResponse, RedisHealthResponse
from app.services.live_cache_service import LiveCacheService


router = APIRouter()


@router.get(
    "/devices/{device_id}/hardware-status",
    response_model=LiveCacheResponse,
    summary="Get latest cached hardware status",
)
def get_cached_hardware_status(device_id: UUID, _: CurrentAdminOrOperatorUserDep) -> LiveCacheResponse:
    data = LiveCacheService().get_latest_hardware_status(device_id)
    return LiveCacheResponse(cache_hit=data is not None, data=data)


@router.get(
    "/devices/{device_id}/weight",
    response_model=LiveCacheResponse,
    summary="Get latest cached weight telemetry",
)
def get_cached_weight(device_id: UUID, _: CurrentAdminOrOperatorUserDep) -> LiveCacheResponse:
    data = LiveCacheService().get_latest_weight(device_id)
    return LiveCacheResponse(cache_hit=data is not None, data=data)


@router.get(
    "/sessions/{session_id}/temp-cart",
    response_model=LiveCacheResponse,
    summary="Get latest cached temporary cart",
)
def get_cached_temp_cart(session_id: UUID, _: CurrentAdminOrOperatorUserDep) -> LiveCacheResponse:
    data = LiveCacheService().get_latest_temp_cart(session_id)
    return LiveCacheResponse(cache_hit=data is not None, data=data)


@router.get(
    "/health/redis",
    response_model=RedisHealthResponse,
    summary="Redis live cache health",
)
def get_redis_health(_: CurrentAdminOrOperatorUserDep) -> RedisHealthResponse:
    return RedisHealthResponse(**LiveCacheService().health())
