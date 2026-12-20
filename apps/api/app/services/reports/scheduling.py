"""Rapports planifiés : périodes relatives, prochaine exécution, envoi e-mail / WhatsApp, boucle d'exécution.

- Les heures sont celles de la pharmacie (America/Port-au-Prince par défaut).
- Un rapport planifié s'exécute avec les droits de la personne qui l'a créé : si elle perd l'accès
  au rapport ou si son compte est désactivé, l'exécution échoue et le motif est affiché.
- Sans SMTP_HOST, les e-mails sont simulés (statut « démo ») ; idem pour WhatsApp sans canal Meta configuré.
- Une seule exécution à la fois, même avec plusieurs workers : verrou consultatif PostgreSQL.
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal, tenant_session
from app.core.permissions import permissions_for_roles
from app.models.report import ReportDelivery, ReportExecution, ReportSchedule
from app.models.tenant import Tenant
from app.models.user import User
from app.services import notify
from app.services.reports import engine
from app.services.reports.catalog import BY_CODE
from app.services.reports.render import fmt_value

log = logging.getLogger("neurynex.reports.scheduler")
LOCK_KEY = 815_150_016  # verrou consultatif : une seule boucle d'envoi à la fois

PERIODS = {
    "today": "Jour même",
    "yesterday": "Veille",
    "previous_week": "Semaine précédente (lundi à dimanche)",
    "last_7_days": "7 derniers jours",
    "month_to_date": "Mois en cours jusqu'au jour même",
    "previous_month": "Mois précédent",
    "last_30_days": "30 derniers jours",
}
FREQUENCIES = {"daily": "Chaque jour", "weekly": "Chaque semaine", "monthly": "Chaque mois"}
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9]{8,15}$")


class ScheduleError(ValueError):
    pass


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.PHARMACY_TIMEZONE)


# ---------------------------------------------------------------- validation

def normalize_recipients(emails: list[str], numbers: list[str]) -> tuple[list[str], list[str]]:
    out_e, out_n = [], []
    for e in emails or []:
        e = e.strip().lower()
        if not e:
            continue
        if not EMAIL_RE.match(e):
            raise ScheduleError(f"Adresse e-mail invalide : {e}")
        if e not in out_e:
            out_e.append(e)
    for n in numbers or []:
        n = re.sub(r"[\s\-().]", "", n or "")
        if not n:
            continue
        if not PHONE_RE.match(n):
            raise ScheduleError(f"Numéro WhatsApp invalide : {n} (format international, ex. +50937000000)")
        n = "+" + n.lstrip("+")
        if n not in out_n:
            out_n.append(n)
    if not out_e and not out_n:
        raise ScheduleError("Ajoutez au moins un destinataire (e-mail ou WhatsApp)")
    if len(out_e) + len(out_n) > 20:
        raise ScheduleError("20 destinataires au plus par planification")
    return out_e, out_n


def validate_timing(frequency: str, hour: int, minute: int, weekday: int | None, day_of_month: int | None) -> None:
    if frequency not in FREQUENCIES:
        raise ScheduleError("Fréquence inconnue")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ScheduleError("Heure invalide")
    if frequency == "weekly" and (weekday is None or not 0 <= weekday <= 6):
        raise ScheduleError("Choisissez le jour de la semaine")
    if frequency == "monthly" and (day_of_month is None or not 1 <= day_of_month <= 28):
        raise ScheduleError("Choisissez un jour du mois entre 1 et 28")


def needs_period(defn: engine.ReportDefinition) -> bool:
    return any(p.kind in ("date", "date_from", "date_to") for p in defn.params)


# ---------------------------------------------------------------- périodes et calendrier

def period_bounds(period: str, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today
    if period == "yesterday":
        d = today - timedelta(days=1)
        return d, d
    if period == "previous_week":
        monday = today - timedelta(days=today.weekday() + 7)
        return monday, monday + timedelta(days=6)
    if period == "last_7_days":
        return today - timedelta(days=6), today
    if period == "month_to_date":
        return today.replace(day=1), today
    if period == "previous_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if period == "last_30_days":
        return today - timedelta(days=29), today
    raise ScheduleError("Période inconnue")


def resolve_params(defn: engine.ReportDefinition, period: str | None, fixed: dict, today: date) -> dict:
    """Paramètres fixes + dates calculées à partir de la période relative, au jour de l'exécution."""
    params = {k: v for k, v in (fixed or {}).items() if v not in (None, "")}
    if not period:
        return params
    first, last = period_bounds(period, today)
    for p in defn.params:
        if p.kind == "date_from":
            params[p.name] = first.isoformat()
        elif p.kind == "date_to":
            params[p.name] = last.isoformat()
        elif p.kind == "date":
            params[p.name] = last.isoformat()
    return params


def next_run(s: ReportSchedule, after: datetime) -> datetime:
    """Prochaine échéance strictement après `after`, à l'heure locale de la pharmacie."""
    tz = _tz()
    local = after.astimezone(tz)
    for i in range(0, 400):
        d = local.date() + timedelta(days=i)
        if s.frequency == "weekly" and d.weekday() != s.weekday:
            continue
        if s.frequency == "monthly" and d.day != s.day_of_month:
            continue
        candidate = datetime.combine(d, time(s.hour, s.minute), tzinfo=tz)
        if candidate > local:
            return candidate.astimezone(UTC)
    raise ScheduleError("Impossible de calculer la prochaine exécution")


def describe(s: ReportSchedule) -> str:
    at = f"{s.hour:02d}:{s.minute:02d}"
    if s.frequency == "daily":
        return f"Chaque jour à {at}"
    if s.frequency == "weekly":
        return f"Chaque {WEEKDAYS[s.weekday or 0]} à {at}"
    return f"Le {s.day_of_month} de chaque mois à {at}"


# ---------------------------------------------------------------- envoi

def _summary_text(ex: ReportExecution, tenant_name: str) -> str:
    lines = [f"{ex.title} - {tenant_name}", ex.summary.get("subtitle", ""), ""]
    for k in ex.summary.get("kpis", []):
        lines.append(f"- {k['label']} : {fmt_value(k['value'], k['kind'])}")
    lines += ["", f"Fichier joint : {ex.file_name}",
              "Rapport envoyé automatiquement par NEURYNEX Pharmacy. Pour modifier ou arrêter cet envoi : "
              "Rapports > Planifications."]
    return "\n".join(lines)


def send_email(ex: ReportExecution, recipient: str, tenant_name: str) -> tuple[str, str | None, str | None]:
    return notify.send_email(recipient, f"[NEURYNEX] {ex.title} - {ex.summary.get('subtitle', '')}",
                             _summary_text(ex, tenant_name),
                             (ex.file_name, ex.content or b"", ex.content_type or "application/octet-stream"))


def send_whatsapp(db: Session, ex: ReportExecution, number: str, tenant_name: str) -> tuple[str, str | None, str | None]:
    return notify.send_whatsapp_document(
        db, number, ex.file_name, ex.content or b"", ex.content_type or "application/octet-stream",
        caption=f"{ex.title} - {ex.summary.get('subtitle', '')}", template=settings.WHATSAPP_REPORT_TEMPLATE,
        template_text=f"{ex.title} - {tenant_name}")


def deliver(db: Session, ex: ReportExecution, emails: list[str], numbers: list[str], tenant_name: str,
            schedule_id=None) -> list[ReportDelivery]:
    out = []
    for e in emails:
        st, pid, err = send_email(ex, e, tenant_name)
        out.append(ReportDelivery(execution_id=ex.id, schedule_id=schedule_id, channel="email", recipient=e,
                                  status=st, provider_id=pid, error=err))
    for n in numbers:
        st, pid, err = send_whatsapp(db, ex, n, tenant_name)
        out.append(ReportDelivery(execution_id=ex.id, schedule_id=schedule_id, channel="whatsapp", recipient=n,
                                  status=st, provider_id=pid, error=err))
    db.add_all(out)
    db.flush()
    return out


# ---------------------------------------------------------------- exécution d'une planification

def run_schedule(db: Session, s: ReportSchedule, now: datetime | None = None, *, advance: bool = True) -> ReportExecution | None:
    """Exécute la planification dans la session du tenant. Ne lève pas : l'erreur est enregistrée."""
    now = now or datetime.now(UTC)
    tenant = db.get(Tenant, s.tenant_id)
    ex = None
    try:
        defn = BY_CODE.get(s.report_code)
        if not defn or not defn.available:
            raise ScheduleError("Rapport inconnu ou plus disponible")
        user = db.get(User, s.created_by)
        if not user or not user.is_active or user.deleted_at is not None:
            raise ScheduleError("Le compte qui a créé cette planification est désactivé : recréez-la")
        if defn.permission not in permissions_for_roles(user.roles):
            raise ScheduleError(f"Le créateur n'a plus la permission {defn.permission}")
        today = now.astimezone(_tz()).date()
        with db.begin_nested():
            ex = engine.run(db, defn, tenant, user, resolve_params(defn, s.period, s.params, today), s.format)
            ex.trigger, ex.schedule_id = "schedule", s.id
        sent = deliver(db, ex, s.emails, s.whatsapp_numbers, tenant.name, schedule_id=s.id)
        failed = [d for d in sent if d.status == "failed"]
        if failed:
            s.last_status = "error" if len(failed) == len(sent) else "partial"
        else:
            s.last_status = "demo" if all(d.status == "demo" for d in sent) else "success"
        s.last_error = "; ".join(f"{d.recipient} : {d.error}" for d in failed)[:2000] or None
        s.last_execution_id = ex.id
    except (engine.ReportError, ScheduleError) as err:
        s.last_status, s.last_error = "error", str(err)
    except Exception as err:  # noqa: BLE001 - la boucle ne doit jamais s'arrêter
        log.exception("Planification %s : échec", s.id)
        s.last_status, s.last_error = "error", f"Erreur interne : {err}"[:2000]
    s.last_run_at = now
    if advance:
        s.next_run_at = next_run(s, now)
    db.flush()
    return ex


def process_due(now: datetime | None = None) -> int:
    """Exécute toutes les planifications arrivées à échéance (tous tenants). Renvoie le nombre traité."""
    now = now or datetime.now(UTC)
    owner = SessionLocal()   # session propriétaire (sans tenant) : lecture de toutes les échéances
    done = 0
    try:
        if not owner.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            return 0
        try:
            due = owner.execute(
                select(ReportSchedule.id, ReportSchedule.tenant_id)
                .where(ReportSchedule.is_active.is_(True), ReportSchedule.next_run_at <= now)
                .order_by(ReportSchedule.next_run_at)
            ).all()
            owner.commit()
            for sid, tid in due:
                with tenant_session(str(tid)) as db:
                    s = db.get(ReportSchedule, sid)
                    if s and s.is_active and s.next_run_at and s.next_run_at <= now:
                        run_schedule(db, s, now)
                        done += 1
        finally:
            owner.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            owner.commit()
    finally:
        owner.close()
    return done


class SchedulerThread(threading.Thread):
    """Boucle intégrée à l'API : rapports planifiés arrivés à échéance et réévaluation des alertes."""

    def __init__(self) -> None:
        super().__init__(name="report-scheduler", daemon=True)
        self.stop_event = threading.Event()

    def run(self) -> None:
        log.info("Planificateur de rapports démarré")
        while not self.stop_event.wait(settings.SCHEDULER_INTERVAL_SECONDS):
            try:
                n = process_due()
                if n:
                    log.info("Planificateur : %s rapport(s) envoyé(s)", n)
            except Exception:  # noqa: BLE001
                log.exception("Planificateur : erreur de boucle")
            try:
                from app.services.alerts import evaluate_all_tenants
                evaluate_all_tenants()   # chaque pharmacie au plus toutes les 15 minutes
            except Exception:  # noqa: BLE001
                log.exception("Alertes : erreur de boucle")

    def stop(self) -> None:
        self.stop_event.set()
