from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables only."""

    model_config = SettingsConfigDict(extra="ignore")

    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "familyhub"
    db_user: str = "familyhub"
    db_password: str = ""

    session_secret: str = Field(min_length=32)
    session_ttl_hours: int = Field(default=336, ge=1, le=24 * 90)
    cookie_secure: bool = False
    app_origin: str = "http://localhost:8080"
    app_timezone: str = "Asia/Taipei"

    login_fail_limit_user: int = 10
    login_fail_limit_ip: int = 50
    login_fail_window_seconds: int = 900

    # ---- External API proof of concept (v0.7 reduced scope). OFF by default.
    # There is NO authentication yet: identity comes only from the TEST_* settings below, which are
    # accepted only in an isolated, non-HTTPS test environment (see app/external/context.py).
    external_api_enabled: bool = False
    external_api_test_mode: bool = False
    external_api_test_user_id: str = ""
    external_api_test_family_id: str = ""
    # Base URL used in the external OpenAPI "servers" entry (no trailing /api/v1).
    public_base_url: str = "http://localhost:8080"

    # ---- Family Bank automatic monthly interest (v0.6). OFF until explicitly activated.
    bank_interest_auto_enabled: bool = False
    # First month settled automatically, "YYYY-MM" (approved: the first full month after activation).
    bank_interest_first_month: str = ""
    # Settlement for month M runs on the 1st of M+1 at/after this local time (Asia/Taipei).
    bank_interest_run_after: str = "00:05"
    bank_interest_check_seconds: int = Field(default=300, ge=10, le=86400)

    # ---- registration security (Phase 3)
    registration_config: str = str(Path(__file__).resolve().parents[2] / "config" / "registration.yaml")
    # "" = no delivery configured (email verification then refuses to start a registration),
    # "smtp" = real delivery, "file" = write messages as JSON files to EMAIL_FILE_DIR (testing only),
    # "memory" = in-process outbox (automated tests only).
    email_backend: Literal["", "smtp", "file", "memory"] = ""
    email_from: str = ""
    email_file_dir: str = "/tmp/familyhub-outbox"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: int = Field(default=10, ge=1, le=60)

    @field_validator("session_secret")
    @classmethod
    def _secret_not_placeholder(cls, v: str) -> str:
        if v.strip() != v or len(set(v)) < 8:
            raise ValueError("SESSION_SECRET must be a random value (openssl rand -hex 32)")
        return v

    @property
    def sqlalchemy_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def allowed_origins(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.app_origin.split(",") if o.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
