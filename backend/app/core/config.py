from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DATABASE_URL = "sqlite:///./smart_vending_demo.db"
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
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
    AUTO_PAY_ON_FINALIZE: bool = True
    DEFAULT_CURRENCY: str = "VND"
    MIN_WALLET_BALANCE_TO_UNLOCK: int = Field(default=50000, ge=0)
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
