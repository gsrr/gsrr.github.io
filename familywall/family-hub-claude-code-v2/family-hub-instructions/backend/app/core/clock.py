"""Single source of 'now' and 'today' so tests can control time."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().app_timezone)


def today() -> date:
    """Business date in the configured local timezone (Asia/Taipei)."""
    return utcnow().astimezone(local_tz()).date()


def local_day_start(d: date) -> datetime:
    """Midnight of a local business date, as an aware datetime."""
    return datetime.combine(d, time(0), tzinfo=local_tz())
