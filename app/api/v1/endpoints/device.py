from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentDeviceCabinetDep, DBSessionDep
from app.schemas.common import ErrorEnvelopeResponse
from app.schemas.session import PendingUnlockResponse
from app.services.shopping_session_service import ShoppingSessionService


router = APIRouter()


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
