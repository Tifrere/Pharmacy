from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import SessionLocal, get_db
from app.core.permissions import permissions_for_roles
from app.core.security import decode_token
from app.models.user import User

bearer = HTTPBearer()


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    try:
        payload = decode_token(creds.credentials)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token invalide")

    if payload.get("typ") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Type de token invalide")

    user = db.get(User, payload["sub"])
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Utilisateur inactif")
    if str(user.tenant_id) != payload["tid"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Tenant incohérent")
    return user


def require_roles(*roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if not set(roles).intersection(set(user.roles or [])):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission insuffisante")
        return user

    return _dep


def require_permission(permission: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        perms = permissions_for_roles(list(user.roles or []))
        if permission not in perms:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Permission manquante: {permission}")
        return user

    return _dep


def tenant_db(user: User = Depends(get_current_user)):
    """Session DB avec app.tenant_id positionné → RLS active."""
    db = SessionLocal()
    db.info["tenant_id"] = user.tenant_id  # tenant + rôle RLS appliqués par core/db.py
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
