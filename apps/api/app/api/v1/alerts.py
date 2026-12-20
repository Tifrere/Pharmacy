"""Alertes intelligentes : liste, compteur, acquittement, réévaluation, réglages des notifications."""
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.config import settings
from app.core.deps import require_permission, tenant_db
from app.models.alert import Alert, AlertNotification
from app.models.user import User
from app.services import alerts as svc
from app.services.reports.scheduling import ScheduleError, normalize_recipients

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _out(a: Alert, users: dict | None = None) -> dict:
    return {
        "id": str(a.id), "rule": a.rule, "severity": a.severity, "severity_label": svc.SEVERITY_LABEL[a.severity],
        "title": a.title, "detail": a.detail, "action": a.action, "link": a.link, "entity_type": a.entity_type,
        "entity_id": a.entity_id, "data": a.data, "status": a.status, "occurrences": a.occurrences,
        "first_seen_at": a.first_seen_at.isoformat(), "last_seen_at": a.last_seen_at.isoformat(),
        "acknowledged_by": (users or {}).get(a.acknowledged_by),
        "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None, "ack_note": a.ack_note,
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
        "notified_at": a.notified_at.isoformat() if a.notified_at else None,
    }


def _refresh_if_stale(db: Session, user: User) -> None:
    if svc.is_stale(svc.get_settings(db, user.tenant_id)) and svc.try_lock(db, user.tenant_id):
        svc.evaluate(db, user.tenant_id)


@router.get("/summary")
def alerts_summary(db: Session = Depends(tenant_db), user: User = Depends(require_permission("dashboard.read"))):
    """Compteur pour la cloche du menu. Réévalue si la dernière évaluation date de plus de 15 minutes."""
    _refresh_if_stale(db, user)
    counts = dict(db.execute(select(Alert.severity, func.count(Alert.id)).where(Alert.status == "open")
                             .group_by(Alert.severity)).all())
    acknowledged = db.scalar(select(func.count(Alert.id)).where(Alert.status == "acknowledged")) or 0
    st = svc.get_settings(db, user.tenant_id)
    return {"open": sum(counts.values()), "acknowledged": int(acknowledged),
            "by_severity": {k: int(counts.get(k, 0)) for k in ("critical", "serious", "warning", "info")},
            "last_evaluated_at": st.last_evaluated_at.isoformat() if st.last_evaluated_at else None}


@router.get("")
def list_alerts(
    state: str = Query("active", pattern="^(active|open|acknowledged|resolved|all)$"),
    severity: str | None = Query(None, pattern="^(critical|serious|warning|info)$"),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(tenant_db), user: User = Depends(require_permission("dashboard.read")),
):
    _refresh_if_stale(db, user)
    stmt = select(Alert)
    if state == "active":
        stmt = stmt.where(Alert.status != "resolved")
    elif state != "all":
        stmt = stmt.where(Alert.status == state)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    rows = db.scalars(stmt.order_by(Alert.resolved_at.desc().nulls_first(), Alert.last_seen_at.desc())
                      .limit(limit)).all()
    order = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
    if state in ("active", "open", "acknowledged"):
        rows = sorted(rows, key=lambda a: (a.status != "open", order[a.severity], a.title))
    users = dict(db.execute(select(User.id, User.full_name)).all())
    return [_out(a, users) for a in rows]


class AckIn(BaseModel):
    note: str | None = Field(None, max_length=500)


@router.post("/{alert_id}/acknowledge")
def acknowledge(alert_id: uuid.UUID, payload: AckIn, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("alerts.manage"))):
    a = db.get(Alert, alert_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alerte introuvable")
    if a.status == "resolved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Alerte déjà résolue")
    a.status, a.acknowledged_by, a.acknowledged_at, a.ack_note = "acknowledged", user.id, datetime.now(UTC), \
        payload.note
    log_action(db, user, "alert.acknowledge", "alert", str(a.id), {"rule": a.rule, "note": payload.note})
    db.flush()
    return _out(a, {user.id: user.full_name})


@router.post("/evaluate")
def evaluate_now(db: Session = Depends(tenant_db), user: User = Depends(require_permission("alerts.manage"))):
    if not svc.try_lock(db, user.tenant_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Une analyse est déjà en cours, réessayez dans un instant")
    res = svc.evaluate(db, user.tenant_id)
    log_action(db, user, "alert.evaluate", "alert", "-", res)
    return res


@router.get("/rules")
def rules(db: Session = Depends(tenant_db), user: User = Depends(require_permission("dashboard.read"))):
    disabled = set(svc.get_settings(db, user.tenant_id).disabled_rules or [])
    return [{"code": r.code, "label": r.label, "description": r.description, "severity": r.severity,
             "severity_label": svc.SEVERITY_LABEL[r.severity], "enabled": r.code not in disabled} for r in svc.RULES]


class SettingsIn(BaseModel):
    disabled_rules: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    whatsapp_numbers: list[str] = Field(default_factory=list)
    notify_min_severity: str = Field("serious", pattern="^(critical|serious|warning|info)$")


def _settings_out(db: Session, st) -> dict:
    from app.services import notify
    return {"disabled_rules": st.disabled_rules, "emails": st.emails, "whatsapp_numbers": st.whatsapp_numbers,
            "notify_min_severity": st.notify_min_severity,
            "last_evaluated_at": st.last_evaluated_at.isoformat() if st.last_evaluated_at else None,
            "email_mode": "smtp" if settings.SMTP_HOST else "demo",
            "whatsapp_mode": "meta" if notify._meta_channel(db)[0] else "demo"}


@router.get("/settings")
def get_settings(db: Session = Depends(tenant_db), user: User = Depends(require_permission("dashboard.read"))):
    return _settings_out(db, svc.get_settings(db, user.tenant_id))


@router.put("/settings")
def put_settings(payload: SettingsIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("alerts.manage"))):
    unknown = set(payload.disabled_rules) - svc.RULE_CODES
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Règle inconnue : {', '.join(sorted(unknown))}")
    emails, numbers = [], []
    raw_e = [e for e in payload.emails if e.strip()]
    raw_n = [n for n in payload.whatsapp_numbers if n.strip()]
    if raw_e or raw_n:
        try:
            emails, numbers = normalize_recipients(raw_e, raw_n)
        except ScheduleError as err:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))
    st = svc.get_settings(db, user.tenant_id)
    st.disabled_rules, st.emails, st.whatsapp_numbers = sorted(set(payload.disabled_rules)), emails, numbers
    st.notify_min_severity, st.updated_by = payload.notify_min_severity, user.id
    st.last_evaluated_at = None       # appliquer les nouvelles règles à la prochaine lecture
    db.flush()
    log_action(db, user, "alert.settings", "alert_settings", str(st.id), payload.model_dump())
    return _settings_out(db, st)


@router.get("/notifications")
def notifications(limit: int = Query(20, ge=1, le=200), db: Session = Depends(tenant_db),
                  _: User = Depends(require_permission("dashboard.read"))):
    rows = db.scalars(select(AlertNotification).order_by(AlertNotification.created_at.desc()).limit(limit)).all()
    return [{"id": str(n.id), "channel": n.channel, "recipient": n.recipient, "status": n.status, "error": n.error,
             "alerts": len(n.alert_ids), "created_at": n.created_at.isoformat()} for n in rows]
