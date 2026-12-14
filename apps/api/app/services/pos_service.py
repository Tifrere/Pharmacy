"""Vente au comptoir (POS).

Une vente POS = N lignes (item_type, item_id, qty) + N paiements.
Chaque ligne sort le stock via stock_service.apply_movement (FEFO si batch absent).
"""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.controlled import ControlledRegister
from app.models.medication import Medication
from app.models.pos import PosPayment, PosSale, PosSaleLine
from app.models.safety import SafetyCheck
from app.services import pricing_service, safety_service, stock_service
from app.services.fefo import pick_fefo


def create_sale(
    db: Session, tenant_id, *,
    warehouse_id, cashier_id, lines: list[dict],
    payments: list[dict] | None = None,
    patient_id=None, customer_id=None, facility_id=None,
    discount: float = 0.0,
    override_safety: bool = False,
    override_reason: str | None = None,
) -> PosSale:
    """Crée une vente POS et sort le stock.

    lines : [{item_type, item_id, quantity, batch_id?}]
    payments : [{method, amount, reference?}] ; si absent → une seule ligne cash
    """
    if not lines:
        raise ValueError("Au moins une ligne requise")

    # Contrôle sécurité (médicaments uniquement)
    med_ids = [l["item_id"] for l in lines if l["item_type"] == "medication"]
    checks = safety_service.run_all(db, patient_id, med_ids)
    blocking = [c for c in checks if c["result"] == "block"]
    if blocking and not override_safety:
        raise ValueError(
            f"Contrôle sécurité bloquant : {blocking[0]['check_type']}"
        )

    sale = PosSale(
        facility_id=facility_id, warehouse_id=warehouse_id,
        cashier_id=cashier_id, patient_id=patient_id, customer_id=customer_id,
        sale_number=f"SALE-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}",
        status="completed", discount=discount,
    )
    db.add(sale); db.flush()

    subtotal = 0.0
    taxes_total = 0.0
    promo_discount = 0.0

    for line in lines:
        item_type = line["item_type"]
        item_id = line["item_id"]
        qty = float(line["quantity"])
        batch_id = line.get("batch_id")

        if batch_id:
            picks = [{"batch_id": batch_id, "location_id": line.get("location_id") or _default_location(db, warehouse_id), "quantity": qty}]
        else:
            picks = pick_fefo(db, warehouse_id, item_type, item_id, qty)

        price_info = pricing_service.resolve_price(db, item_type, item_id)
        promo = pricing_service.active_promotion(db, item_type, item_id)
        unit_price = price_info["unit_price"]
        tax_rate = price_info["tax_rate"]

        for pick in picks:
            q = pick["quantity"]
            stock_service.apply_movement(
                db, tenant_id,
                warehouse_id=warehouse_id, location_id=pick["location_id"],
                item_type=item_type, item_id=item_id, batch_id=pick["batch_id"],
                movement_type="out", quantity=q,
                reference_type="pos_sale", reference_id=sale.id,
                performed_by=cashier_id,
            )
            line_total = unit_price * q
            line_tax = line_total * tax_rate / 100
            promo_discount += pricing_service.apply_discount(unit_price, q, promo)
            subtotal += line_total
            taxes_total += line_tax

            db.add(PosSaleLine(
                sale_id=sale.id, item_type=item_type, item_id=item_id,
                batch_id=pick["batch_id"], quantity=q,
                unit_price=unit_price, tax_rate=tax_rate,
                line_total=line_total + line_tax,
            ))

            # Registre réglementé
            if item_type == "medication":
                med = db.get(Medication, item_id)
                if med and med.is_controlled:
                    db.add(ControlledRegister(
                        tenant_id=tenant_id, medication_id=item_id,
                        batch_id=pick["batch_id"], direction="out",
                        quantity=q, performed_by=cashier_id,
                        notes=f"Vente POS {sale.sale_number}",
                    ))

    sale.subtotal = subtotal
    sale.taxes = taxes_total
    # Remise manuelle + promotions actives (valables à la date du jour, heure locale)
    discount = float(discount or 0) + promo_discount
    sale.discount = discount
    sale.total = subtotal + taxes_total - discount

    if not payments:
        payments = [{"method": "cash", "amount": float(sale.total)}]
    for p in payments:
        db.add(PosPayment(
            sale_id=sale.id, method=p["method"], amount=p["amount"],
            reference=p.get("reference"),
        ))

    # Trace des checks
    for c in checks:
        db.add(SafetyCheck(
            tenant_id=tenant_id, sale_id=sale.id,
            check_type=c["check_type"], result=c["result"],
            details=c["details"],
            acknowledged_by=cashier_id if override_safety else None,
            acknowledged_at=datetime.utcnow() if override_safety else None,
            note=override_reason if override_safety else None,
        ))

    db.flush()
    return sale


def _default_location(db: Session, warehouse_id) -> uuid.UUID:
    from app.models.warehouse import WarehouseLocation, WarehouseZone
    row = db.execute(
        select(WarehouseLocation.id)
        .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
        .where(WarehouseZone.warehouse_id == warehouse_id,
               WarehouseLocation.deleted_at.is_(None))
        .limit(1)
    ).scalar()
    if not row:
        raise ValueError("Aucun emplacement dans l'entrepôt")
    return row
