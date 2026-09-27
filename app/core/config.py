from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DATABASE_URL = "sqlite:///./smart_vending_demo.db"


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
    REDIS_ENABLED: bool = False
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_CONNECT_TIMEOUT_SECONDS: float = 1.0
    REDIS_SOCKET_TIMEOUT_SECONDS: float = 1.0
    REDIS_KEY_PREFIX: str = "smart_vending"
    LIVE_CACHE_TTL_SECONDS: int = 300

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
