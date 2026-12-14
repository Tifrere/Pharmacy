"""Contrôle sécurité avant délivrance ou vente.

Trois vérifications :
- Allergies patient vs médicaments
- Interactions médicamenteuses (paires)
- Médicament réglementé (flag)
Retourne une liste de SafetyCheck (pass|warn|block).
"""
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.medication import Medication
from app.models.safety import Allergy, DrugInteraction


def check_allergies(db: Session, patient_id, medication_ids: list) -> list[dict]:
    if not patient_id or not medication_ids:
        return []
    allergies = db.scalars(
        select(Allergy).where(Allergy.patient_id == patient_id)
    ).all()
    if not allergies:
        return []

    results = []
    for med_id in medication_ids:
        med = db.get(Medication, med_id)
        if not med:
            continue
        for a in allergies:
            allergen = (a.allergen or "").lower()
            if (
                allergen in (med.name or "").lower()
                or allergen in (med.dci or "").lower()
            ):
                results.append({
                    "check_type": "allergy",
                    "result": "block" if a.severity in ("severe", "fatal") else "warn",
                    "details": {
                        "medication_id": str(med_id),
                        "medication_name": med.name,
                        "allergen": a.allergen,
                        "reaction": a.reaction,
                        "severity": a.severity,
                    },
                })
    return results


def check_interactions(db: Session, medication_ids: list) -> list[dict]:
    if len(medication_ids) < 2:
        return []
    # Paires (a,b) et (b,a)

    results = []
    for i, a in enumerate(medication_ids):
        for b in medication_ids[i + 1:]:
            interactions = db.scalars(
                select(DrugInteraction).where(
                    or_(
                        (DrugInteraction.medication_a_id == a) & (DrugInteraction.medication_b_id == b),
                        (DrugInteraction.medication_a_id == b) & (DrugInteraction.medication_b_id == a),
                    )
                )
            ).all()
            for inter in interactions:
                results.append({
                    "check_type": "interaction",
                    "result": "block" if inter.severity == "contraindicated" else "warn",
                    "details": {
                        "medication_a_id": str(inter.medication_a_id),
                        "medication_b_id": str(inter.medication_b_id),
                        "severity": inter.severity,
                        "description": inter.description,
                        "source": inter.source,
                    },
                })
    return results


def check_controlled(db: Session, medication_ids: list) -> list[dict]:
    results = []
    for med_id in medication_ids:
        med = db.get(Medication, med_id)
        if med and med.is_controlled:
            results.append({
                "check_type": "controlled",
                "result": "warn",
                "details": {
                    "medication_id": str(med_id),
                    "name": med.name,
                    "requires_prescription": med.requires_prescription,
                },
            })
    return results


def run_all(db: Session, patient_id, medication_ids: list) -> list[dict]:
    return (
        check_allergies(db, patient_id, medication_ids)
        + check_interactions(db, medication_ids)
        + check_controlled(db, medication_ids)
    )
