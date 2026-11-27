"""Family Location module.

Privacy rules enforced here (server side):
- sharing is off until the member turns it on, per family; nobody can turn it on for someone else
  (there is no API that takes another user's id)
- only members of the family see anything; only members who currently share expose a position
- turning sharing off deletes the stored position in the same transaction
- reports and revocation lock the member's share row, so a report can never land after a revocation
- only the newest fix is kept; an older or equal capture time is rejected (out-of-order delivery)
- coordinates are never logged
"""

import uuid
from datetime import timedelta
from functools import lru_cache
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, invalid
from app.models import FamilyMember, User
from app.models.location import FamilyLocationShare, FamilyMemberLocation
from app.schemas.location import LocationReportIn
from app.services import family as family_svc

MODULE_KEY = "location"


class LocationSettings(BaseSettings):
    """All parameters are configurable (environment variables LOCATION_*)."""

    model_config = SettingsConfigDict(env_prefix="LOCATION_", extra="ignore")

    update_interval_seconds: int = Field(default=60, ge=10, le=3600)
    movement_threshold_meters: int = Field(default=50, ge=5, le=10000)
    stale_seconds: int = Field(default=300, ge=30, le=86400)
    poll_seconds: int = Field(default=45, ge=10, le=600)
    min_update_seconds: int = Field(default=10, ge=0, le=600)  # server-side report rate limit
    max_capture_age_seconds: int = Field(default=600, ge=30)  # older fixes are not "current" positions
    max_future_skew_seconds: int = Field(default=120, ge=0)
    tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    tile_attribution: str = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'


@lru_cache
def get_location_settings() -> LocationSettings:
    return LocationSettings()


def _guard(db: Session, family_id: uuid.UUID, user: User) -> None:
    family_svc.require_member(db, family_id, user)
    family_svc.require_module_enabled(db, family_id, MODULE_KEY)


def _public_settings(s: LocationSettings) -> dict[str, Any]:
    return {
        "update_interval_seconds": s.update_interval_seconds,
        "movement_threshold_meters": s.movement_threshold_meters,
        "stale_seconds": s.stale_seconds,
        "poll_seconds": s.poll_seconds,
        "tile_url": s.tile_url,
        "tile_attribution": s.tile_attribution,
    }


def overview(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    _guard(db, family_id, user)
    s = get_location_settings()
    now = clock.utcnow()
    rows = db.execute(
        select(FamilyMember.user_id, User.display_name, FamilyLocationShare.enabled, FamilyMemberLocation)
        .join(User, User.id == FamilyMember.user_id)
        .outerjoin(
            FamilyLocationShare,
            (FamilyLocationShare.family_id == FamilyMember.family_id) & (FamilyLocationShare.user_id == FamilyMember.user_id),
        )
        .outerjoin(
            FamilyMemberLocation,
            (FamilyMemberLocation.family_id == FamilyMember.family_id)
            & (FamilyMemberLocation.user_id == FamilyMember.user_id)
            & (FamilyLocationShare.enabled.is_(True)),  # never expose a position without active consent
        )
        .where(FamilyMember.family_id == family_id)
        .order_by(FamilyMember.joined_at, FamilyMember.user_id)
    ).all()
    members = []
    my_sharing = False
    for uid, name, enabled, loc in rows:
        sharing = bool(enabled)
        if uid == user.id:
            my_sharing = sharing
        location = None
        if sharing and loc is not None:
            location = {
                "latitude": loc.latitude,
                "longitude": loc.longitude,
                "accuracy": loc.accuracy,
                "captured_at": loc.captured_at,
                "received_at": loc.received_at,
                "stale": (now - loc.captured_at).total_seconds() > s.stale_seconds,
            }
        members.append({"user_id": uid, "display_name": name, "is_me": uid == user.id, "sharing": sharing, "location": location})
    return {"my_sharing": my_sharing, "members": members, "settings": _public_settings(s), "server_time": now}


def _lock_share(db: Session, family_id: uuid.UUID, user_id: uuid.UUID) -> FamilyLocationShare:
    db.execute(
        insert(FamilyLocationShare)
        .values(family_id=family_id, user_id=user_id, enabled=False)
        .on_conflict_do_nothing(index_elements=["family_id", "user_id"])
    )
    share = db.scalar(
        select(FamilyLocationShare)
        .where(FamilyLocationShare.family_id == family_id, FamilyLocationShare.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert share is not None
    return share


def set_sharing(db: Session, family_id: uuid.UUID, user: User, enabled: bool) -> dict[str, Any]:
    """Only ever changes the CALLER's own sharing state."""
    _guard(db, family_id, user)
    share = _lock_share(db, family_id, user.id)
    share.enabled = enabled
    if not enabled:
        loc = db.get(FamilyMemberLocation, (family_id, user.id))
        if loc is not None:
            db.delete(loc)
    db.flush()
    return {"enabled": enabled}


def report(db: Session, family_id: uuid.UUID, user: User, data: LocationReportIn) -> dict[str, Any]:
    """Store the caller's newest fix for this family. The user id always comes from the session."""
    _guard(db, family_id, user)
    s = get_location_settings()
    share = _lock_share(db, family_id, user.id)  # serializes with revocation
    if not share.enabled:
        raise AppError(403, "sharing_disabled", "尚未開啟位置分享")
    now = clock.utcnow()
    captured = data.captured_at
    if captured > now + timedelta(seconds=s.max_future_skew_seconds):
        raise invalid("定位時間不正確", "invalid_capture_time")
    if captured < now - timedelta(seconds=s.max_capture_age_seconds):
        raise invalid("定位資料過舊，未更新", "capture_too_old")
    loc = db.scalar(
        select(FamilyMemberLocation)
        .where(FamilyMemberLocation.family_id == family_id, FamilyMemberLocation.user_id == user.id)
        .with_for_update()
    )
    if loc is not None:
        if captured <= loc.captured_at:
            raise AppError(409, "stale_update", "已有較新的位置，未更新")
        if (now - loc.received_at).total_seconds() < s.min_update_seconds:
            raise AppError(429, "too_frequent", "位置更新太頻繁")
        loc.latitude, loc.longitude, loc.accuracy = data.latitude, data.longitude, data.accuracy
        loc.captured_at, loc.received_at = captured, now
    else:
        loc = FamilyMemberLocation(
            family_id=family_id, user_id=user.id, latitude=data.latitude, longitude=data.longitude,
            accuracy=data.accuracy, captured_at=captured, received_at=now,
        )
        db.add(loc)
    db.flush()
    return {"captured_at": captured, "received_at": now}


# ---------------------------------------------------------------- family hooks

@family_svc.register_summary_provider(MODULE_KEY)
def _summary(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    rows = db.execute(
        select(FamilyLocationShare.user_id).where(
            FamilyLocationShare.family_id == family_id, FamilyLocationShare.enabled.is_(True)
        )
    ).scalars().all()
    return {"sharing_count": len(rows), "my_sharing": user.id in set(rows)}
