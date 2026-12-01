from fastapi import APIRouter

from app.api.v1.endpoints import (
    account_terms,
    academic_demo,
    admin_cabinets,
    admin_inventory_movements,
    admin_products,
    admin_users,
    admin_sessions,
    auth,
    cabinets,
    device,
    device_telemetry,
    device_events,
    debts,
    live,
    orders,
    payments,
    payos_topups,
    qr_access,
    registration_qr,
    session_cart_realtime,
    terms,
    sessions,
    users,
    wallets,
)


api_router = APIRouter()
api_router.include_router(admin_sessions.router, prefix="/admin/sessions", tags=["Admin Sessions"])
api_router.include_router(admin_sessions.device_router, prefix="/device", tags=["Device Reset"])
api_router.include_router(academic_demo.router, prefix="/academic-demo", tags=["Academic Demo"])
api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(admin_cabinets.router, prefix="/admin/cabinets", tags=["Admin Cabinets"])
api_router.include_router(
    admin_inventory_movements.router,
    prefix="/admin/inventory-movements",
    tags=["Admin Inventory Movements"],
)
api_router.include_router(admin_products.router, prefix="/admin/products", tags=["Admin Products"])
api_router.include_router(admin_users.router, prefix="/admin/users", tags=["Admin Users"])
api_router.include_router(cabinets.router, prefix="/cabinets", tags=["Cabinets"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(wallets.router, prefix="/wallets", tags=["Wallets"])
api_router.include_router(payos_topups.router, prefix="/wallets", tags=["Wallets"])
api_router.include_router(debts.router, prefix="/debts", tags=["Debts"])
api_router.include_router(terms.router, prefix="/terms", tags=["Terms Acceptance"])
api_router.include_router(account_terms.router, prefix="/account-terms", tags=["Account Consent"])
api_router.include_router(qr_access.router, prefix="/qr-access", tags=["QR Access"])
api_router.include_router(registration_qr.router, prefix="/registration-qr", tags=["Registration QR"])
api_router.include_router(sessions.router, prefix="/sessions", tags=["Shopping Sessions"])
api_router.include_router(session_cart_realtime.router, prefix="/ws", tags=["Realtime Cart"])
api_router.include_router(device_events.router, prefix="/device-events", tags=["Device Events"])
api_router.include_router(device_telemetry.router, prefix="/device-telemetry", tags=["Device Telemetry"])
api_router.include_router(device.router, prefix="/device", tags=["Device"])
api_router.include_router(live.router, prefix="/live", tags=["Live Cache"])
api_router.include_router(orders.router, prefix="/orders", tags=["Orders"])
api_router.include_router(payments.router, prefix="/payments", tags=["Payments"])
