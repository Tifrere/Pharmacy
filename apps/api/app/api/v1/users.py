import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.user import User as UserModel
from app.schemas.auth import UpdateUserIn, UserOut
from app.schemas.pagination import Page

router = APIRouter(prefix="/users", tags=["users"])


def _to_out(u: UserModel) -> UserOut:
    return UserOut(
        id=str(u.id), email=u.email, full_name=u.full_name,
        roles=list(u.roles or []), is_active=u.is_active,
        last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
    )


@router.get("", response_model=Page[UserOut])
def list_users(
    db: Session = Depends(tenant_db),
    _: UserModel = Depends(require_permission("users.read")),
    q: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
):
    stmt = select(UserModel).where(UserModel.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(UserModel).where(UserModel.deleted_at.is_(None))

    if q:
        like = f"%{q}%"
        cond = or_(UserModel.email.ilike(like), UserModel.full_name.ilike(like))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.order_by(UserModel.email).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[UserOut](items=[_to_out(u) for u in items], total=total, page=page, size=size, pages=pages)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: uuid.UUID,
    payload: UpdateUserIn,
    db: Session = Depends(tenant_db),
    current: UserModel = Depends(require_permission("users.write")),
):
    obj = db.get(UserModel, user_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Utilisateur introuvable")

    # Un admin ne peut pas se retirer son propre rôle admin (soft lock)
    if obj.id == current.id and payload.roles is not None and "admin" not in payload.roles:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Impossible de retirer son propre rôle admin")

    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    log_action(db, current, "users.update", "user", str(obj.id), changes)
    return _to_out(obj)


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    current: UserModel = Depends(require_permission("users.write")),
):
    if str(user_id) == str(current.id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Impossible de se supprimer soi-même")
    obj = db.get(UserModel, user_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Utilisateur introuvable")
    obj.deleted_at = datetime.now(UTC)
    obj.is_active = False
    log_action(db, current, "users.delete", "user", str(obj.id), {})
    return None
