"""Registration security configuration (backend/config/registration.yaml).

Validated strictly at startup: unknown keys, unknown module or game IDs, duplicates, an empty game
list or a missing section for an enabled module are errors (fail closed, never silently skipped).
Only two security modules exist: canvas_game and email_verification.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.config import get_settings

ModuleId = Literal["canvas_game", "email_verification"]
GameId = Literal["moving_ball", "whack_a_mole", "number_sequence", "shape_matching", "odd_one_out", "bubble_pop"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CanvasGameConfig(_Strict):
    selection_mode: Literal["random"] = "random"
    games: list[GameId] = Field(min_length=1)
    required_games: int = Field(default=1, ge=1, le=5)
    challenge_expiry: int = Field(default=60, ge=15, le=600)  # seconds
    max_attempts: int = Field(default=5, ge=1, le=20)  # verification attempts per challenge

    @model_validator(mode="after")
    def _unique(self) -> "CanvasGameConfig":
        if len(set(self.games)) != len(self.games):
            raise ValueError("canvas_game.games contains duplicates")
        return self


class EmailVerificationConfig(_Strict):
    expiry_seconds: int = Field(default=600, ge=60, le=86400)


class RegistrationConfig(_Strict):
    enabled: bool = True
    security_modules: list[ModuleId] = Field(default_factory=list)
    canvas_game: CanvasGameConfig | None = None
    email_verification: EmailVerificationConfig | None = None

    @model_validator(mode="after")
    def _sections(self) -> "RegistrationConfig":
        if len(set(self.security_modules)) != len(self.security_modules):
            raise ValueError("security_modules contains duplicates")
        for m in self.security_modules:
            if getattr(self, m) is None:
                raise ValueError(f"security module '{m}' is enabled but its '{m}' section is missing")
        return self

    def has(self, module: str) -> bool:
        return module in self.security_modules


class _Root(_Strict):
    registration: RegistrationConfig


class RegistrationConfigError(RuntimeError):
    pass


def parse_registration_config(text: str) -> RegistrationConfig:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise RegistrationConfigError(f"registration config is not valid YAML: {e}") from None
    try:
        return _Root.model_validate(data).registration
    except ValidationError as e:
        raise RegistrationConfigError(f"invalid registration config: {e}") from None


_override: RegistrationConfig | None = None


def set_registration_config_override(cfg: RegistrationConfig | None) -> None:
    """Tests only: replace the file-based configuration."""
    global _override
    _override = cfg


def get_registration_config() -> RegistrationConfig:
    return _override if _override is not None else _load_file_config()


@lru_cache
def _load_file_config() -> RegistrationConfig:
    path = Path(get_settings().registration_config)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise RegistrationConfigError(f"cannot read registration config {path}: {e}") from None
    return parse_registration_config(text)
