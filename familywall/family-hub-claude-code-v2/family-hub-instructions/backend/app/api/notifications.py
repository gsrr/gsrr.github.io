import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.notification import NotificationOut, NotificationPage, UnreadOut
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPage)
def list_notifications(
    limit: int = Query(default=30, ge=1, le=100), unread_only: bool = False, before: uuid.UUID | None = None,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Newest first. `before` = id of the last item already shown (cursor)."""
    return svc.list_for(db, user, limit=limit, unread_only=unread_only, before=before)


@router.get("/unread-count", response_model=UnreadOut)
def unread(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread": svc.unread_count(db, user)}


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Marks the notification read. Never changes the related transaction."""
    return svc.mark_read(db, user, notification_id)


@router.post("/read-all", response_model=UnreadOut)
def mark_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.mark_all_read(db, user)
    return {"unread": 0}
