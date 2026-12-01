from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DATABASE_URL = "sqlite:///./smart_vending_demo.db"
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    # A separate opt-in environment, never inferred from DEBUG or client input.
    ACADEMIC_DEMO_MODE: bool = False
    RUNTIME_ENVIRONMENT: str = "production"
    ACADEMIC_DEMO_INSTANCE_ID: str | None = None
    APP_NAME: str = "Smart Grab-and-Go Vending Cabinet System"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    PI_SHARED_API_KEY: str = "demo-pi-key"
    ALLOW_LEGACY_SHARED_DEVICE_KEY: bool = False
    DATABASE_URL: str = Field(default=DEFAULT_DATABASE_URL)
    SECRET_KEY: str = "development-only-change-me"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    QR_TOKEN_TTL_MINUTES: int = 5
    AUTO_CREATE_TABLES: bool = False
    ADMIN_SESSION_HARD_DELETE_ENABLED: bool = False
    ADMIN_RESET_HARDWARE_MAX_AGE_SECONDS: int = Field(default=10, ge=1, le=30)
    AUTO_PAY_ON_FINALIZE: bool = True
    DEFAULT_CURRENCY: str = "VND"
    PAYOS_ENABLED: bool = False
    MOCK_WALLET_TOPUP_ENABLED: bool = False
    PAYOS_CLIENT_ID: str = ""
    PAYOS_API_KEY: str = ""
    PAYOS_CHECKSUM_KEY: str = ""
    PAYOS_PARTNER_CODE: str = ""
    PAYOS_BASE_URL: str = ""
    PAYOS_SANDBOX: bool = False
    PAYOS_RETURN_URL: str = ""
    PAYOS_CANCEL_URL: str = ""
    PAYOS_PAYMENT_LINK_TTL_MINUTES: int = Field(default=15, ge=1, le=1440)
    PAYOS_DESCRIPTION_MAX_LENGTH: int = Field(default=25, ge=1, le=25)
    MIN_WALLET_BALANCE_TO_UNLOCK: int = Field(default=50000, ge=0)
    # Financial behavior and the separately installed daily job are both opt-in.
    DEBT_SETTLEMENT_ENABLED: bool = False
    DEBT_PROCESSING_JOB_ENABLED: bool = False
    # Account documents are separate from purchase/debt consent. Preview never
    # activates a document or writes legal acceptance evidence.
    REGISTRATION_CONSENT_ENABLED: bool = False
    REGISTRATION_TERMS_DRAFT_PREVIEW_ENABLED: bool = False
    PURCHASE_TERMS_VERSION: str = Field(default="2026-10-v1", min_length=1, max_length=64)
    PURCHASE_TERMS_DOCUMENT_SHA256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    PURCHASE_TERMS_DOCUMENT_URL: str | None = None
    DEBT_WRITE_OFF_DAYS: int = Field(default=30, ge=1)
    DEBT_REMINDER_DAYS: list[Annotated[int, Field(gt=0, strict=True)]] = Field(
        default_factory=lambda: [1, 3, 7], min_length=1,
    )
    REDIS_ENABLED: bool = False
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CONNECT_TIMEOUT_SECONDS: float = 1.0
    REDIS_SOCKET_TIMEOUT_SECONDS: float = 1.0
    REDIS_KEY_PREFIX: str = "smart_vending"
    LIVE_CACHE_TTL_SECONDS: int = 300
    MAX_INTERACTION_BUNDLE_ITEMS: int = Field(default=4, ge=1, le=32)

    model_config = SettingsConfigDict(
        # Keep the repository-level environment contract after moving the
        # backend into its monorepo component directory. A backend-local file
        # remains supported and takes precedence when present.
        env_file=(REPOSITORY_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
