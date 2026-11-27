from datetime import date

import pytest

from app.services.recurrence import add_months, effective_date, next_occurrence


def test_add_months_clamps_and_preserves_original_day():
    jan31 = date(2025, 1, 31)
    assert add_months(jan31, 1) == date(2025, 2, 28)
    assert add_months(jan31, 2) == date(2025, 3, 31)
    assert add_months(jan31, 3) == date(2025, 4, 30)
    assert add_months(date(2023, 11, 30), 3) == date(2024, 2, 29)


@pytest.mark.parametrize(
    "today,expected",
    [
        (date(2025, 2, 1), date(2025, 2, 28)),
        (date(2025, 2, 28), date(2025, 2, 28)),  # today stays until local midnight
        (date(2025, 3, 1), date(2025, 3, 31)),
        (date(2025, 4, 1), date(2025, 4, 30)),
        (date(2025, 12, 31), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 31)),
    ],
)
def test_monthly_month_end(today, expected):
    assert next_occurrence(date(2025, 1, 31), "monthly", today) == expected


def test_quarterly_clamp():
    anchor = date(2024, 11, 30)
    assert next_occurrence(anchor, "quarterly", date(2025, 1, 1)) == date(2025, 2, 28)
    assert next_occurrence(anchor, "quarterly", date(2025, 3, 1)) == date(2025, 5, 30)


def test_yearly_leap_day():
    anchor = date(2024, 2, 29)
    assert next_occurrence(anchor, "yearly", date(2024, 3, 1)) == date(2025, 2, 28)
    assert next_occurrence(anchor, "yearly", date(2025, 3, 1)) == date(2026, 2, 28)
    assert next_occurrence(anchor, "yearly", date(2027, 3, 1)) == date(2028, 2, 29)
    assert next_occurrence(anchor, "yearly", date(2028, 2, 29)) == date(2028, 2, 29)


def test_daily_weekly_biweekly():
    anchor = date(2025, 1, 1)  # Wednesday
    assert next_occurrence(anchor, "daily", date(2025, 3, 15)) == date(2025, 3, 15)
    assert next_occurrence(anchor, "weekly", date(2025, 1, 8)) == date(2025, 1, 8)
    assert next_occurrence(anchor, "weekly", date(2025, 1, 9)) == date(2025, 1, 15)
    assert next_occurrence(anchor, "biweekly", date(2025, 1, 9)) == date(2025, 1, 15)
    assert next_occurrence(anchor, "biweekly", date(2025, 1, 16)) == date(2025, 1, 29)


def test_future_anchor_is_returned_unchanged():
    assert next_occurrence(date(2030, 5, 5), "monthly", date(2025, 1, 1)) == date(2030, 5, 5)


def test_large_gap_is_constant_time():
    # 300 years of daily recurrence must not loop
    assert next_occurrence(date(1800, 1, 1), "daily", date(2100, 6, 1)) == date(2100, 6, 1)
    assert next_occurrence(date(1800, 1, 31), "monthly", date(2100, 2, 2)) == date(2100, 2, 28)


def test_effective_date_variants():
    today = date(2025, 6, 10)
    assert effective_date(None, False, None, today) is None
    assert effective_date(date(2025, 6, 1), False, None, today) == date(2025, 6, 1)  # overdue stays
    assert effective_date(date(2025, 6, 1), True, "weekly", today) == date(2025, 6, 15)


def test_unknown_period_type():
    with pytest.raises(ValueError):
        next_occurrence(date(2025, 1, 1), "hourly", date(2025, 2, 1))
