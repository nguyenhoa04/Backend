from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Smart Grab-and-Go Vending Cabinet System"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    PI_SHARED_API_KEY: str = "demo-pi-key"
    DATABASE_URL: str = Field(
        default="postgresql+psycopg://postgres:postgres@localhost:5432/smart_vending"
    )
    SECRET_KEY: str = "change-me"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    QR_TOKEN_TTL_MINUTES: int = 5
    AUTO_CREATE_TABLES: bool = True
    DEFAULT_CURRENCY: str = "VND"
    PAYOS_CLIENT_ID: str = ""
    PAYOS_API_KEY: str = ""
    PAYOS_CHECKSUM_KEY: str = ""
    PAYOS_PARTNER_CODE: str = ""
    PAYOS_BASE_URL: str = ""
    PAYOS_SANDBOX: bool = False
    PAYOS_RETURN_URL: str = ""
    PAYOS_CANCEL_URL: str = ""
    PAYOS_PAYMENT_LINK_TTL_MINUTES: int = 15
    # payOS rejects descriptions longer than 25 characters. Unlinked bank
    # accounts only accept 9, so this can be lowered without a code change.
    PAYOS_DESCRIPTION_MAX_LENGTH: int = 25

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
