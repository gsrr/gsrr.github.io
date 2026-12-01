"""Shared Notification Center service (any module can notify; Family Bank is the first producer).

Consistency rules:
- `notify()` adds the notification row in the caller's database transaction: it is committed together
  with the business change, or rolled back with it (a failed operation leaves no notification).
- Real-time hints are queued on the session and published only AFTER a successful commit
  (`after_commit` hook). A WebSocket failure can never undo a committed financial transaction.
- At delivery time recipients are re-checked against current family membership.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import event, func, or_, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import not_found
from app.core.realtime import manager
from app.models import FamilyMember, Notification, User

log = logging.getLogger(__name__)
_QUEUE_KEY = "realtime_events"


# ---------------------------------------------------------------- after-commit publishing

def queue_event(db: Session, user_ids: list[uuid.UUID], message: dict[str, Any], family_id: uuid.UUID | None = None) -> None:
    db.info.setdefault(_QUEUE_KEY, []).append((list(user_ids), message, family_id))


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    events = session.info.pop(_QUEUE_KEY, None)
    if not events:
        return
    try:
        from app.core.db import get_sessionmaker

        with get_sessionmaker()() as check:
            for user_ids, message, family_id in events:
                if family_id is not None:  # only current members still receive family events
                    members = set(check.scalars(
                        select(FamilyMember.user_id).where(
                            FamilyMember.family_id == family_id, FamilyMember.user_id.in_(user_ids)
                        )
                    ))
                    user_ids = [u for u in user_ids if u in members]
                if user_ids:
                    manager.publish(user_ids, message)
    except Exception:  # noqa: BLE001 - never let delivery problems surface to the business operation
        log.warning("realtime delivery after commit failed")


@event.listens_for(Session, "after_rollback")
def _drop_on_rollback(session: Session) -> None:
    session.info.pop(_QUEUE_KEY, None)


# ---------------------------------------------------------------- create

def serialize(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "family_id": n.family_id,
        "module": n.module,
        "event_type": n.event_type,
        "title": n.title,
        "message": n.message,
        "resource_type": n.resource_type,
        "resource_id": n.resource_id,
        "link": n.link,
        "created_at": n.created_at,
        "read_at": n.read_at,
    }


def notify(
    db: Session,
    recipient_id: uuid.UUID,
    *,
    family_id: uuid.UUID | None,
    module: str,
    event_type: str,
    title: str,
    message: str,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    link: str | None = None,
) -> Notification:
    n = Notification(
        recipient_id=recipient_id, family_id=family_id, module=module, event_type=event_type,
        title=title[:100], message=message[:500], resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None, link=link,
        created_at=clock.utcnow(),
    )
    db.add(n)
    db.flush()
    queue_event(db, [recipient_id], {"type": "notification", "notification": _json(serialize(n))}, family_id)
    return n


def _json(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else (str(v) if isinstance(v, uuid.UUID) else v)) for k, v in d.items()}


# ---------------------------------------------------------------- read side

def _visible(user: User):  # noqa: ANN202
    """Own notifications, and only for families the user still belongs to."""
    member_of = select(FamilyMember.family_id).where(FamilyMember.user_id == user.id)
    return (Notification.recipient_id == user.id) & or_(
        Notification.family_id.is_(None), Notification.family_id.in_(member_of)
    )


def _scope(user: User, family_id: uuid.UUID | None):  # noqa: ANN202
    """Visible notifications; with `family_id`, only that family's plus personal (family-less) ones."""
    cond = _visible(user)
    if family_id is not None:
        cond = cond & or_(Notification.family_id.is_(None), Notification.family_id == family_id)
    return cond


def unread_count(db: Session, user: User, family_id: uuid.UUID | None = None) -> int:
    return db.scalar(
        select(func.count()).select_from(Notification).where(_scope(user, family_id), Notification.read_at.is_(None))
    ) or 0


def list_for(
    db: Session, user: User, limit: int = 30, unread_only: bool = False, before: uuid.UUID | None = None,
    family_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    stmt = select(Notification).where(_scope(user, family_id))
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    if before is not None:
        pivot = db.get(Notification, before)
        if pivot is not None and pivot.recipient_id == user.id:
            stmt = stmt.where(
                (Notification.created_at < pivot.created_at)
                | ((Notification.created_at == pivot.created_at) & (Notification.id < pivot.id))
            )
    rows = list(db.scalars(stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)))
    return {"items": [serialize(n) for n in rows[:limit]], "has_more": len(rows) > limit, "unread": unread_count(db, user, family_id)}


def mark_read(db: Session, user: User, notification_id: uuid.UUID) -> dict[str, Any]:
    n = db.scalar(select(Notification).where(Notification.id == notification_id, _visible(user)))
    if n is None:
        raise not_found("找不到此通知")
    if n.read_at is None:
        n.read_at = clock.utcnow()
        db.flush()
    _sync_others(db, user)
    return serialize(n)


def mark_all_read(db: Session, user: User) -> int:
    res = db.execute(
        update(Notification)
        .where(_visible(user), Notification.read_at.is_(None))
        .values(read_at=clock.utcnow())
        .execution_options(synchronize_session=False)
    )
    _sync_others(db, user)
    return res.rowcount or 0


def _sync_others(db: Session, user: User) -> None:
    """Other tabs/devices of the same user refresh their read state."""
    queue_event(db, [user.id], {"type": "notifications_changed"})
