from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentDeviceCabinetDep, DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.cabinet import CabinetResponse, DeviceInventoryResponse, DeviceInventoryItem, DeviceWeightCalibration
from app.schemas.session import DeviceCurrentSessionResponse, PendingUnlockResponse
from app.services.shopping_session_service import ShoppingSessionService
from app.repositories.cabinet_inventory_repository import CabinetInventoryRepository


router = APIRouter()


@router.get(
    "/inventory",
    response_model=DeviceInventoryResponse,
    response_model_exclude_none=True,
    summary="Get current stock for the authenticated cabinet",
    responses={401: {"model": ErrorEnvelopeResponse}},
)
def get_device_inventory(
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
    sku: list[str] | None = Query(default=None),
    include_weight_calibration: bool = Query(default=False),
) -> DeviceInventoryResponse:
    if device_cabinet is None:
        raise HTTPException(status_code=401, detail="Cabinet-bound device authentication required.")
    requested = set(sku) if sku is not None else None
    items = CabinetInventoryRepository(db).list_by_cabinet_id(device_cabinet.id)
    return DeviceInventoryResponse(
        cabinet_id=device_cabinet.id,
        items=[
            DeviceInventoryItem(sku=item.sku, quantity=item.quantity,
                weight_calibration=DeviceWeightCalibration.model_validate(item.product, from_attributes=True)
                if include_weight_calibration and item.product is not None else None)
            for item in items if requested is None or item.sku in requested
        ],
    )


@router.get(
    "/current-session",
    response_model=DeviceCurrentSessionResponse | None,
    summary="Get the authenticated cabinet's current session",
    description="Allow a Raspberry Pi gateway to recover its session context after a restart.",
    responses={401: {"model": ErrorEnvelopeResponse}},
)
def get_device_current_session(
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> DeviceCurrentSessionResponse | None:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Device cabinet authentication required.",
        )

    session = ShoppingSessionService(db).get_active_session_for_cabinet(device_cabinet.id)
    if session is None:
        return None

    cabinet = session.cabinet
    return DeviceCurrentSessionResponse(
        session_id=session.id,
        session_code=session.session_code,
        user_id=UUID(str(session.user_id)),
        cabinet_id=session.cabinet_id,
        cabinet_code=cabinet.cabinet_code if cabinet else device_cabinet.cabinet_code,
        status=session.status,
    )


@router.get(
    "/cabinet",
    response_model=CabinetResponse,
    summary="Get authenticated device cabinet",
    responses={401: {"model": ErrorEnvelopeResponse}},
)
def get_device_cabinet(
    device_cabinet: CurrentDeviceCabinetDep,
) -> CabinetResponse:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cabinet-bound device authentication required.",
        )
    return device_cabinet


@router.get(
    "/pending-unlock",
    response_model=PendingUnlockResponse | None,
    summary="Get pending unlock session for this device",
    description=(
        "Pi gateway polling endpoint. Trả về session AUTHORIZED đầu tiên của cabinet này "
        "nếu có (user đã scan QR tĩnh và đang chờ tủ mở). "
        "Pi nên gọi endpoint này mỗi ~2 giây trong vòng lặp poll_once(). "
        "Khi nhận được session, Pi gửi UNLOCK qua UART cho ESP32."
    ),
    responses={
        401: {"model": ErrorEnvelopeResponse},
        404: {"model": ErrorEnvelopeResponse},
    },
)
def get_pending_unlock(
    db: DBSessionDep,
    device_cabinet: CurrentDeviceCabinetDep,
) -> PendingUnlockResponse | None:
    if device_cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Device cabinet authentication required.",
        )

    service = ShoppingSessionService(db)
    session = service.get_authorized_session_for_cabinet(device_cabinet.id)
    if session is None:
        return None

    cabinet = session.cabinet
    return PendingUnlockResponse(
        session_id=session.id,
        session_code=session.session_code,
        user_id=UUID(str(session.user_id)),
        cabinet_id=session.cabinet_id,
        cabinet_code=cabinet.cabinet_code if cabinet else device_cabinet.cabinet_code,
    )
