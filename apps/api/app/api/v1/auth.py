import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit, reset_rate_limit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.audit import AuditLog
from app.models.tenant import Tenant
from app.models.user import User
from app.models.user_invitation import UserInvitation
from app.schemas.auth import (
    AcceptInviteIn,
    InviteUserIn,
    LoginIn,
    MeOut,
    RefreshIn,
    RegisterTenantIn,
    TokenOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOCK_MINUTES = 15
INVITE_TTL_DAYS = 7


def _client_ip(request: Request) -> str:
    return request.headers.get("x-forwarded-for", request.client.host if request.client else "unknown")


@router.post("/register-tenant", response_model=TokenOut, status_code=201)
def register_tenant(payload: RegisterTenantIn, db: Session = Depends(get_db)) -> TokenOut:
    if db.scalar(select(Tenant).where(Tenant.slug == payload.tenant_slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Slug déjà utilisé")
    if db.scalar(select(User).where(User.email == payload.admin_email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email déjà utilisé")

    tenant = Tenant(name=payload.tenant_name, slug=payload.tenant_slug)
    db.add(tenant); db.flush()

    admin = User(
        tenant_id=tenant.id, email=payload.admin_email,
        password_hash=hash_password(payload.admin_password),
        full_name=payload.admin_full_name, roles=["admin"],
    )
    db.add(admin); db.flush()

    db.add(AuditLog(tenant_id=tenant.id, user_id=admin.id,
                    action="tenant.registered", entity="tenant", entity_id=str(tenant.id)))
    db.commit()

    return TokenOut(
        access_token=create_access_token(str(admin.id), str(tenant.id), admin.roles),
        refresh_token=create_refresh_token(str(admin.id), str(tenant.id)),
    )


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    rl_key = f"login:{payload.tenant_slug}:{payload.email}:{_client_ip(request)}"
    check_rate_limit(rl_key, LOGIN_MAX_ATTEMPTS, LOGIN_WINDOW_SECONDS)

    tenant = db.scalar(
        select(Tenant).where(Tenant.slug == payload.tenant_slug, Tenant.is_active == True)  # noqa: E712
    )
    if not tenant:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")

    user = db.scalar(select(User).where(User.email == payload.email, User.tenant_id == tenant.id))
    if not user or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")

    # verrouillage
    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise HTTPException(status.HTTP_423_LOCKED, "Compte temporairement verrouillé")

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= LOGIN_MAX_ATTEMPTS:
            user.locked_until = datetime.now(UTC) + timedelta(minutes=LOCK_MINUTES)
            user.failed_login_attempts = 0
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")

    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Compte désactivé")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    db.add(AuditLog(tenant_id=tenant.id, user_id=user.id, action="auth.login",
                    entity="user", entity_id=str(user.id)))
    db.commit()

    reset_rate_limit(rl_key)

    return TokenOut(
        access_token=create_access_token(str(user.id), str(tenant.id), user.roles),
        refresh_token=create_refresh_token(str(user.id), str(tenant.id)),
    )


@router.post("/refresh", response_model=TokenOut)
def refresh(payload: RefreshIn, db: Session = Depends(get_db)) -> TokenOut:
    try:
        data = decode_token(payload.refresh_token)
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token invalide")
    if data.get("typ") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Type de token invalide")

    user = db.get(User, data["sub"])
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Utilisateur inactif")

    return TokenOut(
        access_token=create_access_token(str(user.id), str(user.tenant_id), user.roles),
        refresh_token=create_refresh_token(str(user.id), str(user.tenant_id)),
    )


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user)) -> MeOut:
    return MeOut(id=str(user.id), tenant_id=str(user.tenant_id), email=user.email,
                 full_name=user.full_name, roles=list(user.roles or []))


@router.post("/invite", status_code=201)
def invite_user(
    payload: InviteUserIn,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    if "admin" not in (current.roles or []):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Seul un admin peut inviter")

    # email déjà pris ?
    if db.scalar(select(User).where(User.email == payload.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email déjà utilisé")

    token = secrets.token_urlsafe(48)
    inv = UserInvitation(
        tenant_id=current.tenant_id,
        email=payload.email,
        full_name=payload.full_name,
        roles=payload.roles,
        token=token,
        expires_at=datetime.now(UTC) + timedelta(days=INVITE_TTL_DAYS),
        invited_by=current.id,
    )
    db.add(inv)
    db.add(AuditLog(tenant_id=current.tenant_id, user_id=current.id, action="auth.invite",
                    entity="user_invitation", entity_id=str(inv.id),
                    payload={"email": payload.email, "roles": payload.roles}))
    db.commit()

    # En prod : envoi d'email. Ici on retourne le token pour les tests / démo.
    return {"invitation_id": str(inv.id), "token": token, "expires_at": inv.expires_at.isoformat()}


@router.post("/accept-invite", response_model=TokenOut)
def accept_invite(payload: AcceptInviteIn, db: Session = Depends(get_db)) -> TokenOut:
    inv = db.scalar(select(UserInvitation).where(UserInvitation.token == payload.token))
    if not inv or inv.accepted_at is not None or inv.expires_at < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invitation invalide ou expirée")

    if db.scalar(select(User).where(User.email == inv.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email déjà utilisé")

    user = User(
        tenant_id=inv.tenant_id,
        email=inv.email,
        password_hash=hash_password(payload.password),
        full_name=inv.full_name,
        roles=inv.roles,
        is_active=True,
    )
    db.add(user); db.flush()

    inv.accepted_at = datetime.now(UTC)
    db.add(AuditLog(tenant_id=inv.tenant_id, user_id=user.id, action="auth.invite_accepted",
                    entity="user", entity_id=str(user.id)))
    db.commit()

    return TokenOut(
        access_token=create_access_token(str(user.id), str(user.tenant_id), user.roles),
        refresh_token=create_refresh_token(str(user.id), str(user.tenant_id)),
    )
