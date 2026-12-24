from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "Rental Management System"
    APP_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    TZ: str = "Asia/Phnom_Penh"

    # Default to local SQLite async for instant zero-config local dev; overridden by DATABASE_URL in Docker/Prod
    DATABASE_URL: str = "sqlite+aiosqlite:///./erms_dev.db"

    JWT_SECRET_KEY: str = "erms_dev_only_secret_change_in_production_min_32_chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    SESSION_IDLE_MINUTES: int = 30  # FR-AUTH-009
    SESSION_ABSOLUTE_HOURS: int = 12  # FR-AUTH-009
    RESET_TOKEN_MINUTES: int = 30  # FR-AUTH-003
    INVITE_TOKEN_HOURS: int = 72
    LOGIN_MAX_FAILURES: int = 5  # FR-AUTH-010
    LOGIN_FAILURE_WINDOW_MINUTES: int = 15
    LOGIN_RATE_PER_MINUTE_IP: int = 10  # NFR-SEC-006
    EXPORTS_PER_HOUR: int = 20  # NFR-SEC-006
    COOKIE_SECURE: bool = False  # set true wherever the site is served over HTTPS
    TRUST_PROXY_HEADERS: bool = False  # true only behind the bundled nginx

    # NFR-SEC-004: key for identification numbers, MFA secrets and stored files. Any long random string.
    FIELD_ENCRYPTION_KEY: str = "erms_dev_only_field_key_change_in_production"

    # E-mail for invitations and password resets. Without SMTP_HOST messages are written to OUTBOX_DIR.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "no-reply@example.com"
    OUTBOX_DIR: str = "./outbox"
    PUBLIC_APP_URL: str = "http://localhost:3000"

    # SMS gateway and Telegram bot (DP-04). Empty = the channel is off.
    SMS_GATEWAY_URL: str = ""
    SMS_GATEWAY_TOKEN: str = ""
    SMS_SENDER: str = "ERMS"
    TELEGRAM_BOT_TOKEN: str = ""
    DELIVERY_REPORT_SECRET: str = ""  # signs the delivery reports of the gateway

    # Online payments (DP-02): "" = off, SANDBOX = built-in simulator (never in production), HOSTED = provider with a payment page.
    ONLINE_PAYMENT_PROVIDER: str = ""
    ONLINE_PAYMENT_URL: str = ""
    ONLINE_PAYMENT_KEY: str = ""
    ONLINE_PAYMENT_WEBHOOK_SECRET: str = ""

    # Optional ClamAV daemon for upload scanning (FR-DOC-007)
    CLAMAV_HOST: str = ""
    CLAMAV_PORT: int = 3310

    SEED_DEMO_DATA: bool = True  # set false in production; create the first administrator with app.cli

    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost",
    ]

    UPLOAD_DIR: str = "./uploads"
    MINIO_ENDPOINT: str = ""
    MINIO_ACCESS_KEY: str = ""
    MINIO_SECRET_KEY: str = ""

    ENABLE_BACKGROUND_WORKER: bool = True
    HOUSEKEEPING_INTERVAL_SECONDS: int = 300


def _check_production(s: Settings) -> Settings:
    if s.ENVIRONMENT == "production":
        for name in ("JWT_SECRET_KEY", "FIELD_ENCRYPTION_KEY"):
            value = getattr(s, name)
            if "dev_only" in value or "change_me" in value or len(value) < 32:
                raise RuntimeError(f"{name} must be set to a random value of at least 32 characters in production")
        if s.ONLINE_PAYMENT_PROVIDER == "SANDBOX":
            raise RuntimeError("ONLINE_PAYMENT_PROVIDER=SANDBOX is a simulator and cannot be used in production")
    if s.ONLINE_PAYMENT_PROVIDER == "HOSTED" and not (s.ONLINE_PAYMENT_URL and s.ONLINE_PAYMENT_KEY and len(s.ONLINE_PAYMENT_WEBHOOK_SECRET) >= 16):
        raise RuntimeError("ONLINE_PAYMENT_PROVIDER=HOSTED needs ONLINE_PAYMENT_URL, ONLINE_PAYMENT_KEY and a webhook secret of at least 16 characters")
    return s


@lru_cache
def get_settings() -> Settings:
    return _check_production(Settings())
