import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import CleanStr, StrictModel

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$")
TOKEN = Field(min_length=20, max_length=128)


class RegistrationStartIn(StrictModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    display_name: CleanStr = Field(min_length=1, max_length=50)
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Email 格式不正確")
        return v


class RegistrationStartOut(BaseModel):
    flow_token: str
    expires_at: datetime
    steps: list[str]


class ChallengeIn(StrictModel):
    flow_token: str = TOKEN
    accessible: bool = False  # ask for a keyboard-operable (static) game


class ChallengeOut(BaseModel):
    id: uuid.UUID
    game: str
    params: dict[str, Any]
    expires_at: datetime
    max_attempts: int
    attempts_left: int
    games_required: int
    games_passed: int


class TapIn(StrictModel):
    t: int = Field(ge=0, le=600_000)
    x: float = Field(ge=-1000, le=1000)
    y: float = Field(ge=-1000, le=1000)


class ChallengeVerifyIn(StrictModel):
    flow_token: str = TOKEN
    events: list[TapIn] = Field(min_length=1, max_length=200)


class ChallengeVerifyOut(BaseModel):
    passed: bool
    games_passed: int
    games_required: int
    grant: str | None = None  # single-use canvas_game grant once all required games are passed
    grant_expires_at: datetime | None = None


class EmailSendIn(StrictModel):
    flow_token: str = TOKEN
    game_grant: str | None = Field(default=None, max_length=128)


class EmailSendOut(BaseModel):
    sent: bool
    expires_at: datetime
    resend_after: datetime


class EmailVerifyIn(StrictModel):
    flow_token: str = TOKEN
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class GrantOut(BaseModel):
    grant: str
    grant_expires_at: datetime


class RegisterGrants(StrictModel):
    canvas_game: str | None = Field(default=None, max_length=128)
    email_verification: str | None = Field(default=None, max_length=128)


class RegisterFlowIn(StrictModel):
    flow_token: str = TOKEN
    grants: RegisterGrants = RegisterGrants()


class RegistrationConfigOut(BaseModel):
    enabled: bool
    security_modules: list[str]
    games_required: int
    challenge_expiry: int
    max_attempts: int
    email_expiry_seconds: int
    email_delivery_configured: bool
