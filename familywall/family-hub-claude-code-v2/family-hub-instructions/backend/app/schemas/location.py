import math
import uuid
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from app.schemas.common import StrictModel


class SharingIn(StrictModel):
    enabled: bool


class SharingOut(BaseModel):
    enabled: bool


class LocationReportIn(StrictModel):
    """The member is always the session user: there is deliberately no user id field."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float = Field(ge=0, le=100_000)  # metres
    captured_at: AwareDatetime  # when the device obtained the fix (not when it was sent)

    @field_validator("latitude", "longitude", "accuracy")
    @classmethod
    def _finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("座標必須是有限數值")
        return v


class LocationReportOut(BaseModel):
    captured_at: datetime
    received_at: datetime


class MemberLocation(BaseModel):
    latitude: float
    longitude: float
    accuracy: float
    captured_at: datetime
    received_at: datetime
    stale: bool


class MemberLocationOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    is_me: bool
    sharing: bool
    location: MemberLocation | None


class LocationSettingsOut(BaseModel):
    update_interval_seconds: int
    movement_threshold_meters: int
    stale_seconds: int
    poll_seconds: int
    tile_url: str
    tile_attribution: str


class LocationOverviewOut(BaseModel):
    my_sharing: bool
    members: list[MemberLocationOut]
    settings: LocationSettingsOut
    server_time: datetime
