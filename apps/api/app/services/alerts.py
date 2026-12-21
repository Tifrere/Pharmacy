"""Alertes intelligentes : règles évaluées sur les données de la pharmacie, cycle de vie, notifications.

Cycle de vie d'une alerte :
- « open » dès que la condition apparaît ; une même condition (clé de déduplication) ne crée qu'une alerte ;
- « acknowledged » quand l'équipe l'a vue (elle reste listée tant que la condition dure) ;
- « resolved » automatiquement quand la condition disparaît à l'évaluation suivante.

Notifications : à chaque évaluation, les nouvelles alertes (ou celles dont la gravité augmente) au-dessus du
seuil choisi sont regroupées en un seul message par destinataire (e-mail, WhatsApp).
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.alert import Alert, AlertNotification, AlertSettings
from app.models.batch import Batch
from app.models.finance import CashSession
from app.models.pos import CashRegister
from app.models.stock import StockItem
from app.models.tenant import Tenant
from app.services import notify
from app.services import pricing_service as ps
from app.services.expense_service import _n

log = logging.getLogger("neurynex.alerts")
SEVERITY_ORDER = {"info": 0, "warning": 1, "serious": 2, "critical": 3}
SEVERITY_LABEL = {"critical": "Critique", "serious": "Important", "warning": "À surveiller", "info": "Info"}
STALE_MINUTES = 15
OPEN_SESSION_HOURS = 16
LOCK_KEY = 815_150_017


@dataclass
class Finding:
    rule: str
    key: str
    severity: str
    title: str
    detail: str | None = None
    action: str | None = None
    link: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    data: dict = field(default_factory=dict)


@dataclass
class Rule:
    code: str
    label: str
    description: str
    severity: str
    check: Callable[[Session], list[Finding]]


# ---------------------------------------------------------------- règles

def _reorder(db: Session) -> list[Finding]:
    from app.services.ai import insights
    out = []
    for r in insights.reorder_suggestions(db):
        if r["urgency"] == "rupture":
            out.append(Finding(
                "stock_rupture", f"stock_rupture:{r['item_type']}:{r['item_id']}", "critical",
                f"Rupture : {r['name']}",
                f"Stock disponible nul. Demande prévue {r['daily_demand']:g}/jour.",
                f"Commander {r['suggested_qty']:g} unité(s)"
                + (f" chez {r['supplier_name']}" if r["supplier_name"] else "") + ".",
                "/pharmacy-ai", r["item_type"], r["item_id"], {"suggested_qty": r["suggested_qty"]}))
        elif r["urgency"] == "critique":
            out.append(Finding(
                "stock_critical", f"stock_critical:{r['item_type']}:{r['item_id']}", "serious",
                f"Rupture prévue avant livraison : {r['name']}",
                f"Stock {r['stock']:g}, couverture {r['cover_days']:g} j pour un délai fournisseur de "
                f"{r['lead_time_days']} j (prévision {r['daily_demand']:g}/jour).",
                f"Commander {r['suggested_qty']:g} unité(s) maintenant.", "/pharmacy-ai",
                r["item_type"], r["item_id"], {"cover_days": r["cover_days"]}))
    return out


def _expired_lots(db: Session) -> list[Finding]:
    from app.services.dashboard_service import _item_names
    today = ps.local_today()
    rows = db.execute(
        select(Batch.id, Batch.lot_number, Batch.item_type, Batch.item_id, Batch.expiry_date)
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(Batch.deleted_at.is_(None), Batch.expiry_date < today, StockItem.quantity > 0)
        .group_by(Batch.id)).all()
    tid = db.info.get("tenant_id")
    names = _item_names(db, tid, {(r[2], r[3]) for r in rows}) if rows else {}
    return [Finding("lot_expired", f"lot_expired:{bid}", "critical",
                    f"Lot périmé en stock : {names.get((t, i), {}).get('name', '?')} (lot {lot})",
                    f"Périmé depuis le {exp.strftime('%d/%m/%Y')}.",
                    "Retirer de la vente, mettre en quarantaine puis détruire avec procès-verbal.",
                    "/batches", "batch", str(bid))
            for bid, lot, t, i, exp in rows]


def _expiry_risk(db: Session) -> list[Finding]:
    from app.services.ai import insights
    out = []
    for r in insights.expiry_risks(db):
        if r["expired"] or r["days_left"] > 60 or not r["at_risk_value"]:
            continue
        out.append(Finding(
            "lot_expiry_risk", f"lot_expiry_risk:{r['batch_id']}", "warning",
            f"Invendus probables avant péremption : {r['name']} (lot {r['lot_number']})",
            f"{r['at_risk_qty']:g} unité(s) risquent de périmer le {r['expiry_date'][8:10]}/{r['expiry_date'][5:7]}"
            f" (valeur {_n(r['at_risk_value'])} HTG)",
            r["suggestion"], "/pharmacy-ai", "batch", r["batch_id"], {"at_risk_value": r["at_risk_value"]}))
    return out


def _demand_spike(db: Session) -> list[Finding]:
    """Ventes des 7 derniers jours nettement au-dessus de ce que le modèle prévoyait (épidémie, rupture ailleurs…)."""
    from app.services.ai import forecast as F
    from app.services.dashboard_service import _item_names
    today = ps.local_today()
    hist = F.daily_history(db, today - timedelta(days=1))
    out = []
    cut = today - timedelta(days=8)
    flagged = []
    for key, by_day in hist.items():
        past = {d: q for d, q in by_day.items() if d <= cut}
        if sum(past.values()) <= 0:
            continue
        m = F.model(past, cut, 7)
        if m["method"] not in ("tendance_hebdo", "saisonnier") or m["history_days"] < 42:
            continue
        expected = sum(m["daily"])
        actual = sum(by_day.get(cut + timedelta(days=k + 1), 0.0) for k in range(7))
        if actual >= 10 and actual > expected * 1.5 and actual > expected + 2 * m["sigma_week"]:
            flagged.append((key, actual, expected))
    names = _item_names(db, db.info.get("tenant_id"), {k for k, _, _ in flagged}) if flagged else {}
    for (t, i), actual, expected in flagged:
        name = names.get((t, i), {}).get("name", "?")
        out.append(Finding(
            "demand_spike", f"demand_spike:{t}:{i}", "warning", f"Demande inhabituelle : {name}",
            f"{actual:g} vendus en 7 jours pour {expected:.0f} attendus (+{(actual / expected - 1) * 100:.0f} %)."
            if expected else f"{actual:g} vendus en 7 jours, sans historique comparable.",
            "Vérifier le stock et les commandes ; signaler au pharmacien si cela évoque un phénomène sanitaire.",
            "/pharmacy-ai", t, str(i), {"actual": actual, "expected": round(expected, 1)}))
    return out


def _site_policies(db: Session) -> list[Finding]:
    """Sites passés sous le seuil min appliqué (Optimisation des stocks)."""
    from app.services.ai import optimization
    out = []
    for r in optimization.compute(db)["rows"]:
        if r["policy"] is None or r["status"] not in ("rupture", "sous_min"):
            continue
        out.append(Finding(
            "site_below_min", f"site_below_min:{r['warehouse_id']}:{r['item_type']}:{r['item_id']}", "warning",
            f"Sous le seuil min : {r['name']} ({r['warehouse']})",
            f"Stock {r['stock']:g} + entrées attendues {r['incoming']:g} pour un min de {r['min']:g}.",
            f"Réapprovisionner jusqu'au max ({r['max']:g}) : transfert depuis un autre site ou commande.",
            "/optimisation", r["item_type"], r["item_id"], {"warehouse_id": r["warehouse_id"]}))
    return out


ANOMALY_SEVERITY = {"controlled_spike": "critical", "cash_gaps": "serious", "voids": "serious",
                    "price_below_cost": "warning"}


def _anomalies(db: Session) -> list[Finding]:
    from app.services.ai import insights
    out = []
    for a in insights.anomalies(db):
        for it in a["items"]:
            label = it["label"]
            out.append(Finding(
                f"anomaly_{a['code']}", f"anomaly_{a['code']}:{label.split(' : ')[0][:120]}",
                ANOMALY_SEVERITY.get(a["code"], "warning"), f"{a['title']} : {label.split(' : ')[0]}",
                label, a["detail"], "/pharmacy-ai" if a["code"] != "price_below_cost" else "/prix"))
    return out


def _open_sessions(db: Session) -> list[Finding]:
    limit = datetime.now(UTC) - timedelta(hours=OPEN_SESSION_HOURS)
    regs = dict(db.execute(select(CashRegister.id, CashRegister.name)).all())
    return [Finding("cash_session_open", f"cash_session_open:{s.id}", "warning",
                    f"Caisse ouverte depuis plus de {OPEN_SESSION_HOURS} h : {regs.get(s.register_id, 'caisse')}",
                    f"Ouverte le {s.opened_at.astimezone(ZoneInfo(settings.PHARMACY_TIMEZONE)).strftime('%d/%m %H:%M')}.",
                    "Compter et clôturer la caisse (écran Caisse).", "/caisse", "cash_session", str(s.id))
            for s in db.scalars(select(CashSession).where(CashSession.status == "open",
                                                          CashSession.opened_at < limit))]


def _expenses(db: Session) -> list[Finding]:
    """Dépenses : budget du mois dépassé (ou presque), échéances dépassées, montants anormaux, doublons."""
    from app.services import expense_service as xs
    tid = xs.current_tenant(db)
    if not tid:
        return []
    xs.generate_due(db, tid)
    st = xs.settings_for(db, tid)
    today = ps.local_today()
    out = []
    first, last = xs.month_bounds(today.year, today.month)
    for r in xs.budget_vs_actual(db, first, last)["rows"]:
        if r["pct"] is None or r["pct"] < st.budget_alert_pct:
            continue
        over = r["pct"] >= 100
        out.append(Finding("expense_budget", f"expense_budget:{today:%Y-%m}:{r['category']}",
                           "serious" if over else "warning",
                           f"Budget {'dépassé' if over else 'presque atteint'} : {r['label']} ({r['pct']:.0f} %)",
                           f"{_n(r['actual'])} HTG dépensés pour un budget de {_n(r['budget'])} HTG ce mois-ci.", "Vérifier les dépenses de la catégorie ou réviser le budget.",
                           "/depenses?tab=budgets", "expense_category", r["category"]))
    for e in xs.overdue(db, today, horizon=-1):
        rest = float(e.amount) - float(e.paid_amount)
        out.append(Finding("expense_overdue", f"expense_overdue:{e.id}", "warning",
                           f"Dépense impayée en retard : {e.number}",
                           f"{e.description}, reste {_n(rest)} HTG, échéance du {e.due_date:%d/%m/%Y}.", "Régler la dépense ou corriger son échéance.",
                           f"/depenses?id={e.id}", "expense", str(e.id)))
    for a in xs.anomalies(db, tid, today):
        if a["code"] not in ("unusual_amount", "duplicate"):
            continue
        out.append(Finding("expense_anomaly", f"expense_anomaly:{a['code']}:{a.get('expense_id')}", "warning",
                           a["title"], a["detail"], "Vérifier la pièce justificative et le bénéficiaire.",
                           f"/depenses?id={a.get('expense_id')}", "expense", a.get("expense_id")))
    return out


RULES: list[Rule] = [
    Rule("stock_rupture", "Rupture de stock", "Article vendu dont le stock disponible est nul.", "critical", _reorder),
    Rule("stock_critical", "Rupture prévue avant livraison",
         "Le stock ne couvre pas la demande prévue pendant le délai du fournisseur.", "serious", _reorder),
    Rule("lot_expired", "Lot périmé en stock", "Lot dont la date est passée et qui a encore du stock.", "critical",
         _expired_lots),
    Rule("lot_expiry_risk", "Invendus avant péremption",
         "Lot qui ne sera probablement pas écoulé avant sa date (sous 60 jours), d'après la prévision.", "warning",
         _expiry_risk),
    Rule("demand_spike", "Demande inhabituelle",
         "Ventes de la semaine nettement au-dessus de la prévision (au moins +50 % et 10 unités).", "warning",
         _demand_spike),
    Rule("anomaly_controlled_spike", "Pic de sorties de réglementés",
         "Sorties de la semaine supérieures au double de la moyenne.", "critical", _anomalies),
    Rule("anomaly_cash_gaps", "Écarts de caisse répétés", "Au moins deux clôtures avec écart sur 30 jours.",
         "serious", _anomalies),
    Rule("anomaly_voids", "Annulations inhabituelles", "Plus de 5 % des ventes d'un caissier annulées.",
         "serious", _anomalies),
    Rule("anomaly_price_below_cost", "Prix sous le coût", "Prix de vente inférieur au dernier coût d'achat.",
         "warning", _anomalies),
    Rule("site_below_min", "Site sous son seuil min",
         "Stock d'un site sous le seuil min appliqué dans Optimisation des stocks.", "warning", _site_policies),
    Rule("expense_budget", "Budget de dépenses dépassé",
         "Dépenses du mois d'une catégorie au-delà du seuil d'alerte de son budget (90 % par défaut).", "serious",
         _expenses),
    Rule("expense_overdue", "Dépense impayée en retard", "Dépense validée dont l'échéance est passée.", "warning",
         _expenses),
    Rule("expense_anomaly", "Dépense anormale",
         "Montant très au-dessus de l'habitude de la catégorie, ou doublon possible.", "warning", _expenses),
    Rule("cash_session_open", "Caisse non clôturée", f"Session de caisse ouverte depuis plus de {OPEN_SESSION_HOURS} h.",
         "warning", _open_sessions),
]
RULE_CODES = {r.code for r in RULES}


# ---------------------------------------------------------------- réglages

def get_settings(db: Session, tenant_id) -> AlertSettings:
    """Réglages de la pharmacie, créés au premier accès. INSERT … ON CONFLICT : deux requêtes simultanées
    (cloche du menu + page) ne se gênent plus."""
    from sqlalchemy.dialects.postgresql import insert
    s = db.scalar(select(AlertSettings).where(AlertSettings.tenant_id == tenant_id))
    if not s:
        db.execute(insert(AlertSettings).values(id=uuid.uuid4(), tenant_id=tenant_id, disabled_rules=[], emails=[],
                                                whatsapp_numbers=[], notify_min_severity="serious")
                   .on_conflict_do_nothing(index_elements=["tenant_id"]))
        s = db.scalar(select(AlertSettings).where(AlertSettings.tenant_id == tenant_id))
    return s


def try_lock(db: Session, tenant_id) -> bool:
    """Verrou de transaction par pharmacie : une seule évaluation à la fois (les autres requêtes lisent l'état)."""
    from sqlalchemy import text
    return bool(db.execute(text("SELECT pg_try_advisory_xact_lock(:a, hashtext(:t))"),
                           {"a": LOCK_KEY % 2_000_000_000, "t": str(tenant_id)}).scalar())


# ---------------------------------------------------------------- évaluation

def evaluate(db: Session, tenant_id, *, notify_now: bool = True) -> dict:
    """Évalue toutes les règles actives, met à jour les alertes, envoie les notifications. Ne lève pas."""
    now = datetime.now(UTC)
    st = get_settings(db, tenant_id)
    disabled = set(st.disabled_rules or [])
    findings: dict[str, Finding] = {}
    errors = []
    done_checks = set()
    for rule in RULES:
        if rule.check in done_checks:
            continue
        done_checks.add(rule.check)
        try:
            with db.begin_nested():
                for f in rule.check(db):
                    if f.rule not in disabled:
                        findings[f.key] = f
        except Exception as err:  # noqa: BLE001 - une règle en échec ne bloque pas les autres
            log.exception("Alerte %s : échec de la règle", rule.code)
            errors.append(f"{rule.code} : {err}")

    active = {a.dedupe_key: a for a in db.scalars(select(Alert).where(Alert.status != "resolved"))}
    to_notify: list[Alert] = []
    created = resolved = 0
    for key, f in findings.items():
        a = active.pop(key, None)
        if a is None:
            a = Alert(tenant_id=tenant_id, rule=f.rule, dedupe_key=key, severity=f.severity, title=f.title[:300],
                      detail=f.detail, action=f.action, link=f.link, entity_type=f.entity_type,
                      entity_id=f.entity_id, data=f.data, status="open", first_seen_at=now, last_seen_at=now)
            db.add(a)
            created += 1
        else:
            escalated = SEVERITY_ORDER[f.severity] > SEVERITY_ORDER[a.severity]
            a.severity, a.title, a.detail, a.action, a.data = f.severity, f.title[:300], f.detail, f.action, f.data
            a.last_seen_at = now
            a.occurrences += 1
            if escalated and a.status == "acknowledged":
                a.status = "open"
        if (SEVERITY_ORDER[a.severity] >= SEVERITY_ORDER[st.notify_min_severity]
                and (a.notified_severity is None
                     or SEVERITY_ORDER[a.severity] > SEVERITY_ORDER[a.notified_severity])):
            to_notify.append(a)
    for a in active.values():          # condition disparue
        a.status, a.resolved_at = "resolved", now
        resolved += 1
    st.last_evaluated_at = now
    db.flush()
    sent = send_notifications(db, tenant_id, st, to_notify) if notify_now and to_notify else 0
    return {"created": created, "resolved": resolved, "active": len(findings), "notified": len(to_notify) if sent
            else 0, "errors": errors}


def _message(alerts: list[Alert], tenant_name: str) -> tuple[str, str]:
    worst = max(alerts, key=lambda a: SEVERITY_ORDER[a.severity])
    subject = (f"[NEURYNEX] {len(alerts)} alerte(s) - {tenant_name}" if len(alerts) > 1
               else f"[NEURYNEX] {SEVERITY_LABEL[worst.severity]} : {worst.title}")
    lines = [f"Alertes NEURYNEX Pharmacy - {tenant_name}", ""]
    for a in sorted(alerts, key=lambda a: -SEVERITY_ORDER[a.severity]):
        lines.append(f"[{SEVERITY_LABEL[a.severity]}] {a.title}")
        if a.detail:
            lines.append(f"  {a.detail}")
        if a.action:
            lines.append(f"  Action : {a.action}")
    lines += ["", "Détail et suivi : menu Alertes de NEURYNEX Pharmacy.",
              "Les alertes sont des signaux calculés : la décision reste à l'équipe."]
    return subject[:200], "\n".join(lines)


def send_notifications(db: Session, tenant_id, st: AlertSettings, alerts: list[Alert]) -> int:
    if not (st.emails or st.whatsapp_numbers):
        return 0
    tenant = db.get(Tenant, tenant_id)
    subject, body = _message(alerts, tenant.name if tenant else "")
    ids = [str(a.id) for a in alerts]
    rows = []
    for e in st.emails:
        status, _, err = notify.send_email(e, subject, body)
        rows.append(AlertNotification(tenant_id=tenant_id, alert_ids=ids, channel="email", recipient=e,
                                      status=status, error=err))
    short = body if len(body) < 1500 else body[:1450] + "\n… (suite dans l'application)"
    for n in st.whatsapp_numbers:
        status, _, err = notify.send_whatsapp_text(db, n, short, template=settings.WHATSAPP_ALERT_TEMPLATE)
        rows.append(AlertNotification(tenant_id=tenant_id, alert_ids=ids, channel="whatsapp", recipient=n,
                                      status=status, error=err))
    db.add_all(rows)
    if any(r.status in ("sent", "demo") for r in rows):
        now = datetime.now(UTC)
        for a in alerts:
            a.notified_at, a.notified_severity = now, a.severity
    db.flush()
    return len(rows)


def is_stale(st: AlertSettings) -> bool:
    return st.last_evaluated_at is None or st.last_evaluated_at < datetime.now(UTC) - timedelta(minutes=STALE_MINUTES)


def evaluate_all_tenants() -> int:
    """Pour la boucle d'arrière-plan : réévalue les pharmacies dont l'évaluation date de plus de 15 minutes."""
    from sqlalchemy import text

    from app.core.db import SessionLocal, tenant_session
    owner = SessionLocal()
    n = 0
    try:
        if not owner.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            return 0
        try:
            tids = [t for (t,) in owner.execute(select(Tenant.id).where(Tenant.is_active.is_(True))).all()]
            owner.commit()
            for tid in tids:
                with tenant_session(str(tid)) as db:
                    if is_stale(get_settings(db, tid)) and try_lock(db, tid):
                        evaluate(db, tid)
                        n += 1
        finally:
            owner.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            owner.commit()
    finally:
        owner.close()
    return n
