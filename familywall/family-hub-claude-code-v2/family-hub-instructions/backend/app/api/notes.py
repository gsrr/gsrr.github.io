import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.note import Category, NoteCreate, NoteOut, NotePatch
from app.services import notes as svc

router = APIRouter(prefix="/families/{family_id}/notes", tags=["notes"])


@router.get("", response_model=list[NoteOut])
def list_notes(
    family_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=100),
    share: Literal["all", "private", "shared"] = "all",
    category: Category | None = None,
    task_type: Literal["all", "periodic", "once"] = "all",
    include_expired: bool = True,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return svc.list_notes(
        db, family_id, user, q=q, share=share, category=category, task_type=task_type,
        include_expired=include_expired,
    )


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def create_note(family_id: uuid.UUID, data: NoteCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.create_note(db, family_id, user, data)


@router.get("/{note_id}", response_model=NoteOut)
def get_note(family_id: uuid.UUID, note_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.get_note(db, family_id, note_id, user)


@router.patch("/{note_id}", response_model=NoteOut)
def update_note(
    family_id: uuid.UUID, note_id: uuid.UUID, data: NotePatch,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return svc.update_note(db, family_id, note_id, user, data)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(
    family_id: uuid.UUID, note_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    svc.delete_note(db, family_id, note_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
