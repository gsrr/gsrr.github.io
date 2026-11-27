"""Family membership, invitations and module enablement.

Feature modules plug in through two hooks so this file never imports them:
- removal guards: veto leaving/removal (e.g. the user is the banker or owns notes)
- summary providers: permission-aware card summaries for Family Home
"""

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, conflict, forbidden, invalid, not_found
from app.core.security import hash_token, new_token
from app.models import Family, FamilyInvitation, FamilyMember, FamilyModule, User
from app.modules.registry import MODULES, get_module

INVITATION_TTL = timedelta(hours=24)

RemovalGuard = Callable[[Session, uuid.UUID, uuid.UUID], str | None]
SummaryProvider = Callable[[Session, uuid.UUID, User], dict[str, Any]]

_removal_guards: list[RemovalGuard] = []
_summary_providers: dict[str, SummaryProvider] = {}


def register_removal_guard(fn: RemovalGuard) -> RemovalGuard:
    _removal_guards.append(fn)
    return fn


def register_summary_provider(key: str) -> Callable[[SummaryProvider], SummaryProvider]:
    def deco(fn: SummaryProvider) -> SummaryProvider:
        _summary_providers[key] = fn
        return fn

    return deco


# ---------------------------------------------------------------- access helpers

def get_membership(db: Session, family_id: uuid.UUID, user_id: uuid.UUID) -> FamilyMember | None:
    return db.get(FamilyMember, (family_id, user_id))


def require_member(db: Session, family_id: uuid.UUID, user: User) -> tuple[Family, FamilyMember]:
    """404 for non-members so family existence is not leaked."""
    m = get_membership(db, family_id, user.id)
    fam = db.get(Family, family_id) if m else None
    if not m or not fam:
        raise not_found("找不到此家庭")
    return fam, m


def require_admin(db: Session, family_id: uuid.UUID, user: User) -> tuple[Family, FamilyMember]:
    fam, m = require_member(db, family_id, user)
    if m.role != "admin":
        raise forbidden("只有家庭管理員可以執行此操作")
    return fam, m


def is_module_enabled(db: Session, family_id: uuid.UUID, key: str) -> bool:
    mod = get_module(key)
    if mod is None:
        return False
    row = db.get(FamilyModule, (family_id, key))
    return row.enabled if row else mod.default_enabled


def require_module_enabled(db: Session, family_id: uuid.UUID, key: str) -> None:
    if not is_module_enabled(db, family_id, key):
        raise AppError(403, "module_disabled", "此功能已在這個家庭中停用")


# ---------------------------------------------------------------- families

def members_of(db: Session, family_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    rows = db.execute(
        select(FamilyMember, User.display_name)
        .join(User, User.id == FamilyMember.user_id)
        .where(FamilyMember.family_id.in_(family_ids))
        .order_by(FamilyMember.joined_at, FamilyMember.user_id)
    ).all()
    out: dict[uuid.UUID, list[dict[str, Any]]] = {fid: [] for fid in family_ids}
    for m, name in rows:
        out[m.family_id].append(
            {"user_id": m.user_id, "display_name": name, "role": m.role, "joined_at": m.joined_at}
        )
    return out


def _family_dict(fam: Family, my_role: str, members: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": fam.id,
        "name": fam.name,
        "my_role": my_role,
        "member_count": len(members),
        "members": members,
        "created_at": fam.created_at,
    }


def list_families(db: Session, user: User) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Family, FamilyMember.role)
        .join(FamilyMember, FamilyMember.family_id == Family.id)
        .where(FamilyMember.user_id == user.id)
        .order_by(Family.created_at, Family.id)
    ).all()
    mem = members_of(db, [f.id for f, _ in rows])
    return [_family_dict(f, role, mem[f.id]) for f, role in rows]


def create_family(db: Session, user: User, name: str) -> dict[str, Any]:
    fam = Family(name=name, created_by=user.id)
    db.add(fam)
    db.flush()
    db.add(FamilyMember(family_id=fam.id, user_id=user.id, role="admin"))
    for mod in MODULES:
        db.add(FamilyModule(family_id=fam.id, module_key=mod.key, enabled=mod.default_enabled))
    db.flush()
    db.refresh(fam)
    return _family_dict(fam, "admin", members_of(db, [fam.id])[fam.id])


def get_family(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    fam, m = require_member(db, family_id, user)
    return _family_dict(fam, m.role, members_of(db, [fam.id])[fam.id])


def rename_family(db: Session, family_id: uuid.UUID, user: User, name: str) -> dict[str, Any]:
    fam, m = require_admin(db, family_id, user)
    fam.name = name
    db.flush()
    db.refresh(fam)
    return _family_dict(fam, m.role, members_of(db, [fam.id])[fam.id])


def list_members(db: Session, family_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    require_member(db, family_id, user)
    return members_of(db, [family_id])[family_id]


def _check_can_depart(db: Session, family_id: uuid.UUID, target: FamilyMember) -> None:
    if target.role == "admin":
        admins = db.scalar(
            select(func.count()).select_from(FamilyMember).where(
                FamilyMember.family_id == family_id, FamilyMember.role == "admin"
            )
        )
        if admins <= 1:
            raise conflict("家庭至少需要一位管理員，無法移除最後一位管理員", "last_admin")
    for guard in _removal_guards:
        reason = guard(db, family_id, target.user_id)
        if reason:
            raise conflict(reason, "member_has_data")


def remove_member(db: Session, family_id: uuid.UUID, user: User, target_id: uuid.UUID) -> None:
    if target_id == user.id:
        return leave_family(db, family_id, user)
    require_admin(db, family_id, user)
    # lock family row to serialise membership changes
    db.execute(select(Family.id).where(Family.id == family_id).with_for_update())
    target = get_membership(db, family_id, target_id)
    if not target:
        raise not_found("找不到此成員")
    _check_can_depart(db, family_id, target)
    db.delete(target)
    db.flush()


def leave_family(db: Session, family_id: uuid.UUID, user: User) -> None:
    require_member(db, family_id, user)
    db.execute(select(Family.id).where(Family.id == family_id).with_for_update())
    m = get_membership(db, family_id, user.id)
    assert m is not None
    _check_can_depart(db, family_id, m)
    db.delete(m)
    db.flush()


# ---------------------------------------------------------------- invitations

def _invitation_dict(inv: FamilyInvitation, creator_name: str) -> dict[str, Any]:
    return {
        "id": inv.id,
        "created_at": inv.created_at,
        "expires_at": inv.expires_at,
        "created_by_name": creator_name,
    }


def list_invitations(db: Session, family_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    require_admin(db, family_id, user)
    rows = db.execute(
        select(FamilyInvitation, User.display_name)
        .join(User, User.id == FamilyInvitation.created_by)
        .where(
            FamilyInvitation.family_id == family_id,
            FamilyInvitation.used_at.is_(None),
            FamilyInvitation.revoked_at.is_(None),
            FamilyInvitation.expires_at > clock.utcnow(),
        )
        .order_by(FamilyInvitation.created_at.desc(), FamilyInvitation.id)
    ).all()
    return [_invitation_dict(inv, name) for inv, name in rows]


def create_invitation(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    require_admin(db, family_id, user)
    token = new_token()
    inv = FamilyInvitation(
        family_id=family_id,
        token_hash=hash_token(token),
        created_by=user.id,
        expires_at=clock.utcnow() + INVITATION_TTL,
    )
    db.add(inv)
    db.flush()
    db.refresh(inv)
    return {**_invitation_dict(inv, user.display_name), "token": token}


def revoke_invitation(db: Session, family_id: uuid.UUID, user: User, invitation_id: uuid.UUID) -> None:
    require_admin(db, family_id, user)
    inv = db.get(FamilyInvitation, invitation_id)
    if not inv or inv.family_id != family_id:
        raise not_found("找不到此邀請")
    if inv.used_at is None and inv.revoked_at is None:
        inv.revoked_at = clock.utcnow()
        db.flush()


def join_family(db: Session, user: User, token: str) -> dict[str, Any]:
    now = clock.utcnow()
    inv = db.scalar(
        select(FamilyInvitation)
        .where(FamilyInvitation.token_hash == hash_token(token.strip()))
        .with_for_update()
    )
    if not inv or inv.used_at or inv.revoked_at or inv.expires_at <= now:
        raise invalid("邀請碼無效或已過期", "invalid_invitation")
    if get_membership(db, inv.family_id, user.id):
        raise conflict("你已經是這個家庭的成員", "already_member")
    db.add(FamilyMember(family_id=inv.family_id, user_id=user.id, role="member"))
    inv.used_at = now
    inv.used_by = user.id
    db.flush()
    return get_family(db, inv.family_id, user)


# ---------------------------------------------------------------- modules

def list_modules(db: Session, family_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    require_member(db, family_id, user)
    out = []
    for mod in MODULES:
        enabled = is_module_enabled(db, family_id, mod.key)
        provider = _summary_providers.get(mod.key)
        summary = provider(db, family_id, user) if enabled and provider else None
        out.append({"key": mod.key, "name": mod.name, "enabled": enabled, "summary": summary})
    return out


def set_module_enabled(
    db: Session, family_id: uuid.UUID, user: User, key: str, enabled: bool
) -> list[dict[str, Any]]:
    require_admin(db, family_id, user)
    if get_module(key) is None:
        raise not_found("找不到此功能模組")
    row = db.get(FamilyModule, (family_id, key))
    if row:
        row.enabled = enabled
    else:
        db.add(FamilyModule(family_id=family_id, module_key=key, enabled=enabled))
    db.flush()
    return list_modules(db, family_id, user)


def update_display_name(db: Session, user: User, display_name: str) -> User:
    db.execute(update(User).where(User.id == user.id).values(display_name=display_name))
    user.display_name = display_name
    return user
