import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.family import (
    FamilyCreate, FamilyDetail, FamilyPatch, FamilySummary, InvitationCreated, InvitationOut,
    JoinIn, MemberOut, ModuleOut, ModulePatch,
)
from app.services import family as svc

router = APIRouter(prefix="/families", tags=["families"])


@router.get("", response_model=list[FamilySummary])
def list_families(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.list_families(db, user)


@router.post("", response_model=FamilyDetail, status_code=status.HTTP_201_CREATED)
def create_family(data: FamilyCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.create_family(db, user, data.name)


@router.post("/join", response_model=FamilyDetail)
def join_family(data: JoinIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.join_family(db, user, data.token)


@router.get("/{family_id}", response_model=FamilyDetail)
def get_family(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.get_family(db, family_id, user)


@router.patch("/{family_id}", response_model=FamilyDetail)
def rename_family(
    family_id: uuid.UUID, data: FamilyPatch, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.rename_family(db, family_id, user, data.name)


@router.get("/{family_id}/members", response_model=list[MemberOut])
def list_members(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.list_members(db, family_id, user)


@router.delete("/{family_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    family_id: uuid.UUID, user_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    svc.remove_member(db, family_id, user, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{family_id}/leave", status_code=status.HTTP_204_NO_CONTENT)
def leave_family(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    svc.leave_family(db, family_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{family_id}/invitations", response_model=list[InvitationOut])
def list_invitations(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.list_invitations(db, family_id, user)


@router.post("/{family_id}/invitations", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
def create_invitation(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The plaintext token is returned only once; the DB stores its HMAC."""
    return svc.create_invitation(db, family_id, user)


@router.delete("/{family_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(
    family_id: uuid.UUID, invitation_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> Response:
    svc.revoke_invitation(db, family_id, user, invitation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{family_id}/modules", response_model=list[ModuleOut])
def list_modules(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.list_modules(db, family_id, user)


@router.patch("/{family_id}/modules", response_model=list[ModuleOut])
def patch_module(
    family_id: uuid.UUID, data: ModulePatch, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.set_module_enabled(db, family_id, user, data.key, data.enabled)
