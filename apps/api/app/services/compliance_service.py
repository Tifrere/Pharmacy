"""Conformité : liste des substances réglementées, registre, contrôles.

Autorité : DPM/MT (Direction de la Pharmacie, du Médicament et de la Médecine
Traditionnelle, MSPP). La liste de départ ci-dessous reprend les substances des
conventions internationales (stupéfiants 1961, psychotropes 1971, précurseurs 1988)
couramment rencontrées en officine. Elle est marquée « à vérifier » tant que la
pharmacie ne l'a pas confrontée à la liste officielle DPM/MT en vigueur.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.compliance import ControlledSubstance, ControlledSubstanceEvent
from app.models.controlled import ControlledRegister
from app.models.finance import CashSession
from app.models.inventory import PhysicalInventory
from app.models.medication import Medication
from app.models.pharmacovigilance import AdverseEvent
from app.models.prescription import Prescription
from app.models.stock import StockItem
from app.models.user import User

REFERENCE_LIST: list[tuple[str, str, list[str], str]] = [
    # (nom, catégorie, synonymes, référence)
    ("Morphine", "stupefiant", [], "Convention unique de 1961, tableau I"),
    ("Codéine", "stupefiant", [], "Convention unique de 1961, tableau II"),
    ("Péthidine", "stupefiant", ["mépéridine", "meperidine"], "Convention unique de 1961, tableau I"),
    ("Fentanyl", "stupefiant", [], "Convention unique de 1961, tableau I"),
    ("Méthadone", "stupefiant", [], "Convention unique de 1961, tableau I"),
    ("Oxycodone", "stupefiant", [], "Convention unique de 1961, tableau I"),
    ("Hydromorphone", "stupefiant", [], "Convention unique de 1961, tableau I"),
    ("Diazépam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Alprazolam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Lorazépam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Clonazépam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Bromazépam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Midazolam", "psychotrope", [], "Convention de 1971, tableau IV"),
    ("Phénobarbital", "psychotrope", ["phenobarbitone"], "Convention de 1971, tableau IV"),
    ("Méthylphénidate", "psychotrope", [], "Convention de 1971, tableau II"),
    ("Éphédrine", "precurseur", [], "Convention de 1988, tableau I"),
    ("Pseudoéphédrine", "precurseur", [], "Convention de 1988, tableau I"),
]


class ComplianceError(ValueError):
    pass


def normalize(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def _event(db: Session, action: str, *, user_id=None, substance_id=None, medication_id=None,
           reason: str | None = None, details: dict | None = None) -> None:
    db.add(ControlledSubstanceEvent(action=action, user_id=user_id, substance_id=substance_id,
                                    medication_id=medication_id, reason=reason, details=details or {}))


# ---------------------------------------------------------------- référentiel

def _aliases(aliases, key: str) -> list[str]:
    """Autres noms normalisés, sans doublon ni répétition du nom principal."""
    out: list[str] = []
    for a in aliases:
        n = normalize(a)
        if n and n != key and n not in out:
            out.append(n)
    return out


def ensure_reference(db: Session) -> None:
    """Installe la liste de départ DPM/MT pour la pharmacie courante (une seule fois)."""
    def seeded() -> bool:
        return bool(db.scalar(select(func.count()).select_from(ControlledSubstance)
                              .where(ControlledSubstance.source == "dpm_mt")))
    if seeded():
        return
    # Plusieurs requêtes simultanées (première ouverture de l'écran) : un seul installe la liste.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('nx_cs_seed:' || current_setting('app.tenant_id', true)))"))
    if seeded():
        return
    existing = {k for (k,) in db.execute(select(ControlledSubstance.key))}
    for name, cat, aliases, ref in REFERENCE_LIST:
        key = normalize(name)
        if key in existing:
            continue
        db.add(ControlledSubstance(name=name, key=key, aliases=_aliases(aliases, key),
                                   category=cat, source="dpm_mt", reference=ref, to_verify=True))
    db.flush()
    _event(db, "seed", details={"count": len(REFERENCE_LIST),
                                "note": "Liste de départ (conventions internationales) à confronter à la liste DPM/MT"})
    db.flush()


def active_substances(db: Session) -> list[ControlledSubstance]:
    ensure_reference(db)
    return list(db.scalars(select(ControlledSubstance).where(ControlledSubstance.is_active.is_(True))))


def match(med: Medication, substances: list[ControlledSubstance]) -> ControlledSubstance | None:
    """Substance réglementée reconnue dans la DCI (ou, à défaut, le nom) du médicament."""
    text = f" {normalize(med.dci)} {normalize(med.name)} "
    for s in substances:
        for k in [s.key, *(s.aliases or [])]:
            if k and f" {k} " in text:
                return s
    return None


def add_local(db: Session, *, name: str, category: str, aliases: list[str], reason: str, user_id,
              source: str = "local", reference: str | None = None) -> ControlledSubstance:
    """Ajoute une substance : ajout local (désactivable) ou substance officielle DPM/MT (verrouillée)."""
    ensure_reference(db)
    key = normalize(name)
    if not key:
        raise ComplianceError("Nom de substance invalide")
    s = db.scalar(select(ControlledSubstance).where(ControlledSubstance.key == key))
    if s and s.is_active:
        raise ComplianceError(f"{s.name} figure déjà dans la liste ({'DPM/MT' if s.source == 'dpm_mt' else 'ajout local'})")
    if s:
        s.is_active = True
        s.reason = reason
        _event(db, "reactivate", user_id=user_id, substance_id=s.id, reason=reason)
    else:
        s = ControlledSubstance(name=name.strip(), key=key, aliases=_aliases(aliases, key),
                                category=category, source=source, reference=reference, reason=reason,
                                created_by=user_id)
        db.add(s); db.flush()
        _event(db, "add", user_id=user_id, substance_id=s.id, reason=reason,
               details={"name": s.name, "category": category, "source": source, "reference": reference})
    db.flush()
    return s


def deactivate(db: Session, s: ControlledSubstance, *, reason: str, user_id) -> ControlledSubstance:
    if s.source == "dpm_mt":
        raise ComplianceError("Substance de la liste DPM/MT : elle ne peut pas être retirée (pas de déclassement)")
    if not s.is_active:
        raise ComplianceError("Substance déjà retirée")
    s.is_active = False
    s.reason = reason
    _event(db, "deactivate", user_id=user_id, substance_id=s.id, reason=reason)
    db.flush()
    return s


def confirm_reference(db: Session, *, reference: str, user_id) -> int:
    """Le pharmacien atteste avoir confronté la liste à la liste officielle DPM/MT en vigueur."""
    ensure_reference(db)
    rows = db.scalars(select(ControlledSubstance).where(ControlledSubstance.source == "dpm_mt",
                                                        ControlledSubstance.to_verify.is_(True))).all()
    for r in rows:
        r.to_verify = False
    _event(db, "confirm_reference", user_id=user_id, reason=reference, details={"count": len(rows)})
    db.flush()
    return len(rows)


def flag_medication(db: Session, med: Medication, *, user_id) -> Medication:
    sub = match(med, active_substances(db))
    med.is_controlled = True
    med.requires_prescription = True
    _event(db, "flag_medication", user_id=user_id, medication_id=med.id,
           substance_id=sub.id if sub else None, details={"medication": med.name})
    db.flush()
    return med


def guard_unflag(db: Session, med: Medication, changes: dict, *, user_id) -> None:
    """Refuse de retirer le statut réglementé d'un médicament qui contient une substance listée."""
    if changes.get("is_controlled") is False and med.is_controlled:
        sub = match(med, active_substances(db))
        if sub:
            _event(db, "unflag_refused", user_id=user_id, medication_id=med.id, substance_id=sub.id,
                   details={"medication": med.name})
            db.flush()
            raise ComplianceError(
                f"{med.name} contient {sub.name}, substance réglementée "
                f"({'liste DPM/MT' if sub.source == 'dpm_mt' else 'ajout local'}) : déclassement interdit")


# ---------------------------------------------------------------- registre

def is_controlled(db: Session, medication_id) -> bool:
    med = db.get(Medication, medication_id)
    return bool(med and med.is_controlled)


def record(db: Session, *, medication_id, batch_id, direction: str, quantity: float, performed_by,
           notes: str, witness_by=None, prescription_id=None, patient_id=None) -> ControlledRegister | None:
    """Écrit une ligne au registre si le médicament est réglementé."""
    if not is_controlled(db, medication_id) or not quantity:
        return None
    entry = ControlledRegister(medication_id=medication_id, batch_id=batch_id, direction=direction,
                               quantity=abs(quantity), performed_by=performed_by, witness_by=witness_by,
                               prescription_id=prescription_id, patient_id=patient_id, notes=notes)
    db.add(entry)
    db.flush()
    return entry


def balances(db: Session) -> list[dict]:
    """Par médicament réglementé : solde du registre, stock physique et écart."""
    meds = db.scalars(select(Medication).where(Medication.is_controlled.is_(True),
                                               Medication.deleted_at.is_(None)).order_by(Medication.name)).all()
    reg = {m: (float(i or 0), float(o or 0)) for m, i, o in db.execute(
        select(ControlledRegister.medication_id,
               func.sum(ControlledRegister.quantity).filter(ControlledRegister.direction == "in"),
               func.sum(ControlledRegister.quantity).filter(ControlledRegister.direction == "out"))
        .group_by(ControlledRegister.medication_id))}
    stock = {m: float(q or 0) for m, q in db.execute(
        select(StockItem.item_id, func.sum(StockItem.quantity))
        .where(StockItem.item_type == "medication").group_by(StockItem.item_id))}
    subs = active_substances(db)
    out = []
    for m in meds:
        i, o = reg.get(m.id, (0.0, 0.0))
        bal = i - o
        st = stock.get(m.id, 0.0)
        sub = match(m, subs)
        out.append({"medication_id": m.id, "name": m.name, "dci": m.dci,
                    "substance": sub.name if sub else None, "category": sub.category if sub else None,
                    "register_in": round(i, 3), "register_out": round(o, 3), "register_balance": round(bal, 3),
                    "stock": round(st, 3), "gap": round(st - bal, 3)})
    return out


def adjust(db: Session, *, medication_id, batch_id, direction: str, quantity: float, reason: str,
           user: User, witness_id) -> ControlledRegister:
    """Écriture de régularisation (ouverture du registre, casse, destruction) : témoin obligatoire."""
    med = db.get(Medication, medication_id)
    if not med or not med.is_controlled:
        raise ComplianceError("Médicament non réglementé")
    b = db.get(Batch, batch_id)
    if not b or b.item_id != med.id:
        raise ComplianceError("Lot inconnu pour ce médicament")
    if witness_id == user.id:
        raise ComplianceError("Le témoin doit être une autre personne que l'opérateur")
    w = db.get(User, witness_id)
    if not w or w.tenant_id != user.tenant_id or not w.is_active:
        raise ComplianceError("Témoin inconnu")
    entry = ControlledRegister(medication_id=med.id, batch_id=b.id, direction=direction, quantity=quantity,
                               performed_by=user.id, witness_by=w.id, notes=f"Régularisation : {reason}")
    db.add(entry)
    db.flush()
    return entry


def export_csv(db: Session, first: date, last: date) -> str:
    """Registre de la période, avec solde courant par médicament (format tableur, séparateur ;)."""
    from app.services.dashboard_service import _day_start
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    rows = db.execute(
        select(ControlledRegister, Medication.name, Medication.dci, Batch.lot_number,
               Prescription.prescriber_name, User.full_name)
        .join(Medication, Medication.id == ControlledRegister.medication_id)
        .outerjoin(Batch, Batch.id == ControlledRegister.batch_id)
        .outerjoin(Prescription, Prescription.id == ControlledRegister.prescription_id)
        .outerjoin(User, User.id == ControlledRegister.performed_by)
        .order_by(Medication.name, ControlledRegister.performed_at)
    ).all()
    witnesses = dict(db.execute(select(User.id, User.full_name)).all())
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Date", "Médicament", "DCI", "Lot", "Entrée", "Sortie", "Solde", "Ordonnance",
                "Prescripteur", "Opérateur", "Témoin", "Motif"])
    running: dict[uuid.UUID, float] = {}
    for r, name, dci, lot, prescriber, operator in rows:
        q = float(r.quantity)
        running[r.medication_id] = running.get(r.medication_id, 0.0) + (q if r.direction == "in" else -q)
        if not (start <= r.performed_at < end):
            continue
        w.writerow([
            r.performed_at.astimezone(start.tzinfo).strftime("%Y-%m-%d %H:%M"), name, dci or "", lot or "",
            f"{q:g}" if r.direction == "in" else "", f"{q:g}" if r.direction == "out" else "",
            f"{running[r.medication_id]:g}", "oui" if r.prescription_id else "non", prescriber or "",
            operator or "", witnesses.get(r.witness_by, "") if r.witness_by else "", r.notes or "",
        ])
    return buf.getvalue()


# ---------------------------------------------------------------- contrôles

def run_checks(db: Session) -> dict:
    now = datetime.now(UTC)
    today = date.today()
    subs = active_substances(db)
    findings: list[dict] = []

    def add(code, severity, title, detail, count, action=None, items=None):
        findings.append({"code": code, "severity": severity, "title": title, "detail": detail,
                         "count": count, "action": action, "items": items or []})

    # 1. Médicaments contenant une substance listée mais non marqués réglementés
    unflagged = []
    for m in db.scalars(select(Medication).where(Medication.deleted_at.is_(None),
                                                 Medication.is_controlled.is_(False))):
        s = match(m, subs)
        if s:
            unflagged.append({"id": str(m.id), "label": f"{m.name} ({s.name})"})
    add("unflagged_controlled", "critical", "Médicaments à marquer réglementés",
        "Ils contiennent une substance de la liste mais se vendent sans ordonnance ni registre.",
        len(unflagged), "flag", unflagged)

    # 2. Registre ≠ stock
    gaps = [b for b in balances(db) if abs(b["gap"]) > 1e-6]
    add("register_gap", "critical", "Écarts entre registre et stock",
        "Le solde du registre doit être égal au stock physique. Régularisez avec un témoin.",
        len(gaps), "adjust",
        [{"id": str(g["medication_id"]), "label": f"{g['name']} : registre {g['register_balance']:g}, stock {g['stock']:g}"}
         for g in gaps])

    # 3. Sorties de réglementés sans ordonnance (90 derniers jours)
    since = now - timedelta(days=90)
    no_rx = db.scalar(select(func.count()).select_from(ControlledRegister).where(
        ControlledRegister.direction == "out", ControlledRegister.prescription_id.is_(None),
        ControlledRegister.witness_by.is_(None), ControlledRegister.performed_at >= since)) or 0
    add("out_without_prescription", "serious", "Sorties de réglementés sans ordonnance",
        "Sur les 90 derniers jours, hors régularisations avec témoin.", int(no_rx))

    # 4. Lots périmés encore en stock
    expired = db.execute(
        select(Batch.lot_number, func.sum(StockItem.quantity))
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(Batch.expiry_date < today, Batch.status != "recalled")
        .group_by(Batch.lot_number).having(func.sum(StockItem.quantity) > 0)
    ).all()
    add("expired_in_stock", "serious", "Lots périmés encore en stock",
        "À mettre en quarantaine puis détruire avec procès-verbal.", len(expired), None,
        [{"id": lot, "label": f"Lot {lot} : {float(q):g}"} for lot, q in expired])

    # 5. Dernier inventaire validé
    last_inv = db.scalar(select(func.max(PhysicalInventory.validated_at)))
    stale = last_inv is None or last_inv < now - timedelta(days=90)
    add("inventory_overdue", "warning", "Inventaire physique de plus de 90 jours",
        "Aucun inventaire validé." if last_inv is None else f"Dernier inventaire validé le {last_inv:%d/%m/%Y}.",
        1 if stale else 0)

    # 6. Ordonnances reçues non traitées depuis plus de 7 jours
    old_rx = db.scalar(select(func.count()).select_from(Prescription).where(
        Prescription.status == "received", Prescription.issued_date < today - timedelta(days=7))) or 0
    add("stale_prescriptions", "warning", "Ordonnances reçues non validées depuis plus de 7 jours",
        "À valider ou à archiver par un pharmacien.", int(old_rx))

    # 7. Pharmacovigilance : déclarations en brouillon depuis plus de 7 jours
    pv = db.scalar(select(func.count()).select_from(AdverseEvent).where(
        AdverseEvent.status == "draft", AdverseEvent.reported_at < now - timedelta(days=7))) or 0
    add("pv_drafts", "warning", "Effets indésirables non transmis",
        "Déclarations en brouillon depuis plus de 7 jours.", int(pv))

    # 8. Caisses ouvertes depuis plus de 24 h
    long_open = db.scalar(select(func.count()).select_from(CashSession).where(
        CashSession.status == "open", CashSession.opened_at < now - timedelta(hours=24))) or 0
    add("cash_open_too_long", "warning", "Caisses ouvertes depuis plus de 24 h",
        "Clôturez chaque caisse en fin de journée avec comptage.", int(long_open))

    ok = sum(1 for f in findings if f["count"] == 0)
    weights = {"critical": 3, "serious": 2, "warning": 1}
    max_score = sum(weights[f["severity"]] for f in findings)
    lost = sum(weights[f["severity"]] for f in findings if f["count"])
    to_verify = sum(1 for s in subs if s.to_verify)
    return {
        "score": round((max_score - lost) / max_score * 100),
        "passed": ok, "total": len(findings),
        "findings": sorted(findings, key=lambda f: (f["count"] == 0, list(weights).index(f["severity"]))),
        "reference_to_verify": to_verify,
        "generated_at": now.isoformat(),
    }
