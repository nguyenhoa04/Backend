from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin_cabinets,
    auth,
    cabinets,
    device,
    device_telemetry,
    device_events,
    live,
    orders,
    payments,
    qr_access,
    registration_qr,
    sessions,
    users,
    wallets,
)


api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(admin_cabinets.router, prefix="/admin/cabinets", tags=["Admin Cabinets"])
api_router.include_router(cabinets.router, prefix="/cabinets", tags=["Cabinets"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(wallets.router, prefix="/wallets", tags=["Wallets"])
api_router.include_router(qr_access.router, prefix="/qr-access", tags=["QR Access"])
api_router.include_router(registration_qr.router, prefix="/registration-qr", tags=["Registration QR"])
api_router.include_router(sessions.router, prefix="/sessions", tags=["Shopping Sessions"])
api_router.include_router(device_events.router, prefix="/device-events", tags=["Device Events"])
api_router.include_router(device_telemetry.router, prefix="/device-telemetry", tags=["Device Telemetry"])
api_router.include_router(device.router, prefix="/device", tags=["Device"])
api_router.include_router(live.router, prefix="/live", tags=["Live Cache"])
api_router.include_router(orders.router, prefix="/orders", tags=["Orders"])
api_router.include_router(payments.router, prefix="/payments", tags=["Payments"])
