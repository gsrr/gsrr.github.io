"""Caller identity for the external API proof of concept.

There is no external authentication in this PoC. The caller is ALWAYS the configured test user acting
in the configured test family (EXTERNAL_API_TEST_USER_ID / EXTERNAL_API_TEST_FAMILY_ID). Nothing in
a request (headers, query, body) can choose another identity. All authorization is then done by the
existing service layer exactly as for the website (roles, ownership, private notes, family isolation).

Fail closed: if the API is enabled but test mode is off, or the configuration is missing/invalid, or
the user is not (or no longer) a member of the family, every business request is refused (503).
"""

import uuid
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.models import FamilyMember, User


@dataclass(frozen=True)
class Caller:
    user: User
    family_id: uuid.UUID
    role: str


class ExternalConfigError(RuntimeError):
    pass


def validate_external_config(s: Settings | None = None) -> None:
    """Startup guard: unauthenticated test mode must never run on an HTTPS/production site."""
    s = s or get_settings()
    if not s.external_api_test_mode:
        return
    targets = [s.public_base_url, *s.allowed_origins]
    if s.cookie_secure or any(t.lower().startswith("https://") or "kyotozuiryu.com" in t.lower() for t in targets):
        raise ExternalConfigError(
            "EXTERNAL_API_TEST_MODE is only allowed in an isolated plain-HTTP test environment "
            "(PUBLIC_BASE_URL/APP_ORIGIN must not be HTTPS or the production domain, COOKIE_SECURE must be false)"
        )


def _not_configured(msg: str) -> AppError:
    return AppError(503, "external_api_not_configured", msg)


def current_caller(db: Session = Depends(get_db)) -> Caller:
    s = get_settings()
    if not s.external_api_test_mode:
        raise _not_configured("External API authentication is not implemented; only the isolated test mode is available")
    try:
        user_id = uuid.UUID(s.external_api_test_user_id)
        family_id = uuid.UUID(s.external_api_test_family_id)
    except ValueError:
        raise _not_configured("EXTERNAL_API_TEST_USER_ID / EXTERNAL_API_TEST_FAMILY_ID are missing or invalid") from None
    user = db.get(User, user_id)
    member = db.get(FamilyMember, (family_id, user_id)) if user else None
    if user is None or member is None:
        raise _not_configured("The configured test user is not a member of the configured test family")
    return Caller(user=user, family_id=family_id, role=member.role)
