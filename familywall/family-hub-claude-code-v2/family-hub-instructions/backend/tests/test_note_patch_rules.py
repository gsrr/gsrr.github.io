"""Unit tests for inline metadata patch semantics (no DB)."""

from datetime import date

import pytest

from app.core.errors import AppError
from app.models import Note
from app.schemas.note import NotePatch
from app.services.notes import apply_patch

TODAY = date(2025, 3, 10)


def make(**kw) -> Note:
    base = dict(title="t", content="", category="general", event_date=None, shared=False,
                period_enabled=False, period_type=None)
    base.update(kw)
    return Note(**base)


def test_enable_period_on_undated_note_uses_today_and_monthly():
    n = make()
    apply_patch(n, NotePatch(period_enabled=True), TODAY)
    assert (n.period_enabled, n.period_type, n.event_date) == (True, "monthly", TODAY)


def test_enable_period_keeps_existing_date():
    n = make(event_date=date(2025, 1, 31))
    apply_patch(n, NotePatch(period_enabled=True), TODAY)
    assert n.event_date == date(2025, 1, 31)  # anchor preserved; effective = Mar 31


def test_disable_period_retains_effective_date():
    n = make(event_date=date(2025, 1, 31), period_enabled=True, period_type="monthly")
    apply_patch(n, NotePatch(period_enabled=False), TODAY)
    assert (n.period_enabled, n.period_type, n.event_date) == (False, None, date(2025, 3, 31))


def test_change_cycle_uses_current_effective_date_as_anchor():
    n = make(event_date=date(2025, 1, 31), period_enabled=True, period_type="monthly")
    apply_patch(n, NotePatch(period_type="weekly"), TODAY)
    assert (n.period_type, n.event_date) == ("weekly", date(2025, 3, 31))


def test_edit_date_resets_anchor():
    n = make(event_date=date(2025, 1, 31), period_enabled=True, period_type="monthly")
    apply_patch(n, NotePatch(event_date=date(2025, 3, 15)), TODAY)
    assert n.event_date == date(2025, 3, 15)


def test_cannot_clear_date_of_periodic_note():
    n = make(event_date=date(2025, 1, 31), period_enabled=True, period_type="monthly")
    with pytest.raises(AppError) as e:
        apply_patch(n, NotePatch(event_date=None), TODAY)
    assert e.value.status == 422


def test_clear_date_of_nonperiodic_note():
    n = make(event_date=date(2025, 1, 31))
    apply_patch(n, NotePatch(event_date=None), TODAY)
    assert n.event_date is None


def test_period_type_without_enabling_is_rejected():
    with pytest.raises(AppError):
        apply_patch(make(), NotePatch(period_type="daily"), TODAY)


def test_null_title_rejected():
    with pytest.raises(AppError):
        apply_patch(make(), NotePatch(title=None), TODAY)
