"""Recurring date arithmetic (pure functions, O(1), no loops over occurrences).

The stored `event_date` is the anchor. The effective date is the earliest occurrence that is
on or after `today` (local Asia/Taipei date). Month-based cycles clamp the anchor day to the
last day of the target month while preserving the original day for later months
(Jan 31 -> Feb 28 -> Mar 31). Yearly Feb 29 -> Feb 28 in non-leap years, Feb 29 in leap years.
"""

import calendar
from datetime import date, timedelta

DAY_STEPS = {"daily": 1, "weekly": 7, "biweekly": 14}
MONTH_STEPS = {"monthly": 1, "quarterly": 3, "yearly": 12}


def add_months(anchor: date, months: int) -> date:
    total = anchor.year * 12 + (anchor.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def next_occurrence(anchor: date, period_type: str, today: date) -> date:
    if anchor >= today:
        return anchor
    if period_type in DAY_STEPS:
        step = DAY_STEPS[period_type]
        delta = (today - anchor).days
        k = -(-delta // step)  # ceil
        return anchor + timedelta(days=k * step)
    if period_type in MONTH_STEPS:
        step = MONTH_STEPS[period_type]
        months_diff = (today.year - anchor.year) * 12 + (today.month - anchor.month)
        n = max(months_diff // step, 0)
        candidate = add_months(anchor, n * step)
        if candidate < today:
            candidate = add_months(anchor, (n + 1) * step)
        return candidate
    raise ValueError(f"unknown period type: {period_type}")


def effective_date(
    event_date: date | None, period_enabled: bool, period_type: str | None, today: date
) -> date | None:
    if event_date is None:
        return None
    if period_enabled and period_type:
        return next_occurrence(event_date, period_type, today)
    return event_date
