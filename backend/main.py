from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.error_handlers import register_exception_handlers
from app.api.router import api_router
from app.core.config import settings
from app.db.base import Base
from app.db.session import engine


API_DESCRIPTION = """
Backend for the Smart Grab-and-Go Vending Cabinet System.

This API manages users, wallets, QR cabinet access, shopping sessions, orders, payments,
and Raspberry Pi device events. The backend is the source of truth for session state,
order state, wallet balance, wallet transactions, and payment outcome.
""".strip()

OPENAPI_TAGS = [
    {"name": "Health", "description": "Health and service availability endpoints."},
    {"name": "Cabinets", "description": "Cabinet registration and Raspberry Pi device credential management."},
    {"name": "Users", "description": "User registration, lookup, and basic account access."},
    {"name": "Wallets", "description": "Wallet creation, wallet lookup, and mock top-up operations."},
    {"name": "QR Access", "description": "QR token generation and validation for cabinet access."},
    {"name": "Registration QR", "description": "Registration QR token validation for onboarding flows."},
    {"name": "Shopping Sessions", "description": "Shopping session creation, lookup, and cart finalization."},
    {"name": "Device Events", "description": "Raspberry Pi event ingestion for cabinet and session lifecycle tracking."},
    {"name": "Orders", "description": "Order creation and order lookup for shopping sessions."},
    {"name": "Payments", "description": "Internal wallet payments, refunds, and opt-in payOS order payment links."},
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Validate before any automatic schema creation or request is served.
    from sqlalchemy.orm import Session
    from app.services.academic_demo_service import validate_runtime
    with Session(engine) as db:
        validate_runtime(db)
    if settings.AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description=API_DESCRIPTION,
    debug=settings.DEBUG,
    version="0.1.0",
    lifespan=lifespan,
    openapi_tags=OPENAPI_TAGS,
)

register_exception_handlers(app)

app.include_router(api_router)


@app.get("/", tags=["Health"], summary="Root endpoint", description="Simple root endpoint with service metadata.")
def root() -> dict[str, str]:
    return {
        "app": settings.APP_NAME,
        "status": "ok",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"], summary="Health check", description="Basic health-check endpoint for uptime checks.")
def health_check() -> dict[str, str]:
    return {"status": "healthy"}
