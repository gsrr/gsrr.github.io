"""Family Notes module: visibility, ownership, inline metadata edits and recurrence."""

import uuid
from datetime import date
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import forbidden, invalid, not_found
from app.models import Note, User
from app.schemas.note import NoteCreate, NotePatch
from app.services import family as family_svc
from app.services.recurrence import effective_date

MODULE_KEY = "notes"


def _visible_clause(family_id: uuid.UUID, user_id: uuid.UUID):  # noqa: ANN202
    return (Note.family_id == family_id) & ((Note.owner_id == user_id) | Note.shared.is_(True))


def _guard(db: Session, family_id: uuid.UUID, user: User) -> None:
    family_svc.require_member(db, family_id, user)
    family_svc.require_module_enabled(db, family_id, MODULE_KEY)


def serialize(note: Note, owner_name: str, user: User, today: date) -> dict[str, Any]:
    eff = effective_date(note.event_date, note.period_enabled, note.period_type, today)
    return {
        "id": note.id,
        "title": note.title,
        "content": note.content,
        "category": note.category,
        "shared": note.shared,
        "event_date": note.event_date,
        "effective_date": eff,
        "days_until": (eff - today).days if eff else None,
        "period_enabled": note.period_enabled,
        "period_type": note.period_type,
        "owner": {"id": note.owner_id, "display_name": owner_name},
        "permissions": {"can_edit": note.owner_id == user.id},
        "created_at": note.created_at,
        "updated_at": note.updated_at,
    }


def sort_key(n: dict[str, Any]) -> tuple:
    """Upcoming (dated, >= today) ascending, then undated, then expired descending; id tie-break."""
    d = n["days_until"]
    if d is None:
        return (1, 0, str(n["id"]))
    if d >= 0:
        return (0, d, str(n["id"]))
    return (2, -d, str(n["id"]))


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_notes(
    db: Session,
    family_id: uuid.UUID,
    user: User,
    *,
    q: str | None = None,
    share: Literal["all", "private", "shared"] = "all",
    category: str | None = None,
    task_type: Literal["all", "periodic", "once"] = "all",
    include_expired: bool = True,
) -> list[dict[str, Any]]:
    _guard(db, family_id, user)
    stmt = (
        select(Note, User.display_name)
        .join(User, User.id == Note.owner_id)
        .where(_visible_clause(family_id, user.id))
    )
    if q:
        pat = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(or_(Note.title.ilike(pat, escape="\\"), Note.content.ilike(pat, escape="\\")))
    if share == "private":
        stmt = stmt.where(Note.shared.is_(False))
    elif share == "shared":
        stmt = stmt.where(Note.shared.is_(True))
    if category:
        stmt = stmt.where(Note.category == category)
    if task_type == "periodic":
        stmt = stmt.where(Note.period_enabled.is_(True))
    elif task_type == "once":
        stmt = stmt.where(Note.period_enabled.is_(False))
    today = clock.today()
    items = [serialize(n, name, user, today) for n, name in db.execute(stmt).all()]
    if not include_expired:
        items = [n for n in items if n["days_until"] is None or n["days_until"] >= 0]
    items.sort(key=sort_key)
    return items


def count_visible(db: Session, family_id: uuid.UUID, user: User) -> int:
    return db.scalar(select(func.count()).select_from(Note).where(_visible_clause(family_id, user.id))) or 0


def _load_visible(db: Session, family_id: uuid.UUID, note_id: uuid.UUID, user: User) -> tuple[Note, str]:
    row = db.execute(
        select(Note, User.display_name)
        .join(User, User.id == Note.owner_id)
        .where(Note.id == note_id, _visible_clause(family_id, user.id))
    ).first()
    if not row:
        raise not_found("找不到此便利貼")
    return row[0], row[1]


def _load_owned(db: Session, family_id: uuid.UUID, note_id: uuid.UUID, user: User) -> tuple[Note, str]:
    note, name = _load_visible(db, family_id, note_id, user)
    if note.owner_id != user.id:
        raise forbidden("只有建立者可以修改此便利貼")
    return note, name


def get_note(db: Session, family_id: uuid.UUID, note_id: uuid.UUID, user: User) -> dict[str, Any]:
    _guard(db, family_id, user)
    note, name = _load_visible(db, family_id, note_id, user)
    return serialize(note, name, user, clock.today())


def create_note(
    db: Session, family_id: uuid.UUID, user: User, data: NoteCreate, details: NotePatch | None = None
) -> dict[str, Any]:
    """Create a note with the defaults (general, undated, private, non-periodic).

    `details` (used by the external API) applies the same rules as an inline edit in the SAME
    transaction, so category/date/sharing/recurrence follow exactly the existing semantics."""
    _guard(db, family_id, user)
    note = Note(
        family_id=family_id,
        owner_id=user.id,
        title=data.title,
        content=data.content or "",
        category="general",
        event_date=None,
        shared=False,
        period_enabled=False,
        period_type=None,
    )
    if details is not None:
        apply_patch(note, details, clock.today())
    db.add(note)
    db.flush()
    db.refresh(note)
    return serialize(note, user.display_name, user, clock.today())


def apply_patch(note: Note, data: NotePatch, today: date) -> None:
    """Apply an inline metadata/content patch. Pure with respect to the DB (testable)."""
    fs = data.model_fields_set
    for field in ("title", "content", "category", "shared"):
        if field in fs:
            value = getattr(data, field)
            if value is None:
                raise invalid(f"{field} 不可為空")
            setattr(note, field, value)

    old_eff = effective_date(note.event_date, note.period_enabled, note.period_type, today)
    enabled_target = note.period_enabled
    if "period_enabled" in fs:
        if data.period_enabled is None:
            raise invalid("period_enabled 不可為空")
        enabled_target = data.period_enabled
    date_given = "event_date" in fs

    if date_given:
        if data.event_date is None and enabled_target:
            raise invalid("週期提醒必須有日期", "date_required")
        note.event_date = data.event_date  # editing the date resets the anchor

    if enabled_target and not note.period_enabled:  # enabling
        if note.event_date is None:
            note.event_date = today
        note.period_type = data.period_type if "period_type" in fs and data.period_type else "monthly"
        note.period_enabled = True
    elif not enabled_target and note.period_enabled:  # disabling keeps the displayed date
        if not date_given:
            note.event_date = old_eff
        note.period_type = None
        note.period_enabled = False
    elif "period_type" in fs:
        if not enabled_target:
            if data.period_type is not None:
                raise invalid("請先啟用週期", "period_disabled")
        else:
            if data.period_type is None:
                raise invalid("週期類型不可為空")
            if data.period_type != note.period_type:
                if not date_given:
                    note.event_date = old_eff  # current effective date becomes the new anchor
                note.period_type = data.period_type


def update_note(
    db: Session, family_id: uuid.UUID, note_id: uuid.UUID, user: User, data: NotePatch
) -> dict[str, Any]:
    _guard(db, family_id, user)
    note, name = _load_owned(db, family_id, note_id, user)
    today = clock.today()
    apply_patch(note, data, today)
    db.flush()
    db.refresh(note)
    return serialize(note, name, user, today)


def delete_note(db: Session, family_id: uuid.UUID, note_id: uuid.UUID, user: User) -> None:
    _guard(db, family_id, user)
    note, _ = _load_owned(db, family_id, note_id, user)
    db.delete(note)
    db.flush()


# ---------------------------------------------------------------- family hooks

@family_svc.register_removal_guard
def _owns_notes(db: Session, family_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    n = db.scalar(
        select(func.count()).select_from(Note).where(Note.family_id == family_id, Note.owner_id == user_id)
    )
    if n:
        return f"此成員在這個家庭仍有 {n} 張便利貼，請先刪除後再離開"
    return None


@family_svc.register_summary_provider(MODULE_KEY)
def _summary(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    return {"count": count_visible(db, family_id, user)}
