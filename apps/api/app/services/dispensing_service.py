"""Délivrance d'une ordonnance.

Workflow :
1. Valider l'ordonnance (status received → validated).
2. Délivrer :
   - Pour chaque ligne : pick FEFO, contrôle sécurité, sortie stock via
     reservation_service.consume() ou stock_service.apply_movement()
   - Créer Dispensing + DispensingLine
   - Créer ControlledRegister entries si médicament réglementé
   - Enregistrer SafetyCheck si warn/block (block → refus sauf override admin)
   - Mettre à jour prescription_line.quantity_dispensed
   - Mettre à jour prescription.status (partially_dispensed|dispensed)
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.medication import Medication
from app.models.prescription import Prescription, PrescriptionLine
from app.models.safety import SafetyCheck
from app.services import pricing_service, safety_service, stock_service
from app.services.fefo import pick_fefo


def deliver_prescription(
    db: Session, tenant_id, *,
    prescription_id,
    warehouse_id,
    location_id,
    dispensed_by,
    override_safety: bool = False,
    override_reason: str | None = None,
    insurance_covered: float = 0.0,
) -> Dispensing:
    """Délivre une ordonnance validée (ou partiellement délivrée).

    - Si override_safety=False, un check "block" lève ValueError.
    - Les checks "warn" sont tracés (SafetyCheck) mais n'empêchent pas.
    """
    presc = db.get(Prescription, prescription_id)
    if not presc:
        raise ValueError("Ordonnance introuvable")
    if presc.status not in ("validated", "partially_dispensed"):
        raise ValueError(f"Statut {presc.status} incompatible")

    # Lignes à délivrer : celles avec quantity_prescribed > quantity_dispensed
    lines = db.scalars(
        select(PrescriptionLine).where(
            PrescriptionLine.prescription_id == prescription_id,
            PrescriptionLine.quantity_prescribed > PrescriptionLine.quantity_dispensed,
        )
    ).all()
    if not lines:
        raise ValueError("Rien à délivrer")

    # 1. Contrôle sécurité sur l'ensemble des médicaments restants
    med_ids = [l.medication_id for l in lines]
    checks = safety_service.run_all(db, presc.patient_id, med_ids)

    blocking = [c for c in checks if c["result"] == "block"]
    if blocking and not override_safety:
        raise ValueError(
            f"Contrôle sécurité bloquant : {blocking[0]['check_type']} "
            f"({blocking[0]['details']})"
        )

    # 2. Créer le dispensing
    disp = Dispensing(
        prescription_id=presc.id, patient_id=presc.patient_id,
        warehouse_id=warehouse_id, dispensed_by=dispensed_by,
        insurance_covered=insurance_covered,
    )
    db.add(disp); db.flush()

    total = 0.0
    promo_discount = 0.0
    for line in lines:
        remaining = float(line.quantity_prescribed) - float(line.quantity_dispensed)
        if remaining <= 0:
            continue

        # Pick FEFO
        picks = pick_fefo(db, warehouse_id, "medication", line.medication_id, remaining)

        # Prix
        price_info = pricing_service.resolve_price(db, "medication", line.medication_id)
        promo = pricing_service.active_promotion(db, "medication", line.medication_id)

        med = db.get(Medication, line.medication_id)

        for pick in picks:
            qty = pick["quantity"]
            # Sortie stock
            stock_service.apply_movement(
                db, tenant_id,
                warehouse_id=warehouse_id, location_id=pick["location_id"],
                item_type="medication", item_id=line.medication_id,
                batch_id=pick["batch_id"], movement_type="out", quantity=qty,
                reference_type="dispensing", reference_id=disp.id,
                reason=f"Délivrance ordonnance {presc.id}",
                performed_by=dispensed_by,
            )
            unit_price = price_info["unit_price"]
            db.add(DispensingLine(
                dispensing_id=disp.id, item_type="medication",
                item_id=line.medication_id, batch_id=pick["batch_id"],
                quantity=qty, unit_price=unit_price,
                controlled_flag=bool(med and med.is_controlled),
                prescription_line_id=line.id,
            ))
            total += unit_price * qty
            promo_discount += pricing_service.apply_discount(unit_price, qty, promo)

            # Registre réglementé
            if med and med.is_controlled:
                db.add(ControlledRegister(
                    tenant_id=tenant_id, medication_id=line.medication_id,
                    batch_id=pick["batch_id"], direction="out", quantity=qty,
                    prescription_id=presc.id, patient_id=presc.patient_id,
                    dispensing_id=disp.id, performed_by=dispensed_by,
                    notes=f"Délivrance ordonnance {presc.id}",
                ))

        line.quantity_dispensed = float(line.quantity_prescribed)

    # Promotions actives : déduites du montant total de la délivrance
    total = max(0.0, total - promo_discount)
    disp.total_amount = total
    disp.patient_paid = max(0.0, total - insurance_covered)

    # 3. Checks de sécurité tracés
    for c in checks:
        db.add(SafetyCheck(
            tenant_id=tenant_id, dispensing_id=disp.id,
            check_type=c["check_type"], result=c["result"],
            details=c["details"],
            acknowledged_by=dispensed_by if override_safety else None,
            acknowledged_at=datetime.utcnow() if override_safety else None,
            note=override_reason if override_safety else None,
        ))

    # 4. Statut ordonnance
    all_lines = db.scalars(
        select(PrescriptionLine).where(PrescriptionLine.prescription_id == presc.id)
    ).all()
    if all(float(l.quantity_dispensed) >= float(l.quantity_prescribed) for l in all_lines):
        presc.status = "dispensed"
    else:
        presc.status = "partially_dispensed"

    db.flush()
    return disp
