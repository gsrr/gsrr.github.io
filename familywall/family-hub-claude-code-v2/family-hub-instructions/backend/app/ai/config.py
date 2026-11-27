"""AI settings (environment variables, prefix AI_). Everything is configurable; AI is OFF by default.

Defaults are the proposed values from Enhancement SPEC v0.5 §5 and are NOT approved final numbers.
Prices are deliberately unset: with an unknown price every AI request is refused.
"""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AISettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AI_", extra="ignore")

    enabled: bool = False  # feature flag
    kill_switch: bool = False  # emergency stop (a DB flag `ai_kill_switch` also stops AI at runtime)
    provider: str = "mock"

    user_daily_limit: int = Field(default=10, ge=0)
    user_per_minute: int = Field(default=3, ge=0)
    family_daily_limit: int = Field(default=30, ge=0)
    max_input_tokens: int = Field(default=1000, ge=1)  # including the prompt
    max_output_tokens: int = Field(default=200, ge=1)  # including billable reasoning, if any
    global_concurrency: int = Field(default=5, ge=1)
    max_retries: int = Field(default=1, ge=0, le=3)  # each retry re-reserves and counts toward limits
    timeout_seconds: float = Field(default=20, gt=0)

    daily_budget_twd: Decimal = Field(default=Decimal("10"), ge=0)
    monthly_budget_twd: Decimal = Field(default=Decimal("150"), ge=0)
    # Price per 1,000,000 tokens in TWD, already converted with a conservative exchange rate.
    input_price_twd_per_mtok: Decimal | None = None
    output_price_twd_per_mtok: Decimal | None = None


@lru_cache
def get_ai_settings() -> AISettings:
    return AISettings()
