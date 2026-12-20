"""Vente au comptoir (POS).

Une vente POS = N lignes (item_type, item_id, qty) + N paiements.
Chaque ligne sort le stock via stock_service.apply_movement (FEFO si batch absent).
"""
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, select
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
    offline: dict | None = None,
) -> PosSale:
    """Crée une vente POS et sort le stock.

    lines : [{item_type, item_id, quantity, batch_id?}]
    payments : [{method, amount, reference?, provider?, mobile_payment_id?}] ; si absent → une seule ligne cash
    offline : vente faite pendant une coupure, renvoyée par la caisse à la reconnexion
        {sync_id, sale_number, sold_at, prices: [{unit_price, tax_rate, discount}] (une entrée par ligne)}.
        Le client a payé le prix affiché hors ligne : il est conservé (écart signalé). Si le stock a été
        sorti entre-temps, la vente est enregistrée quand même et le manque signalé pour régularisation.
    """
    warnings: list[str] = []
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
        sale_number=(offline or {}).get("sale_number")
        or f"SALE-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}",
        status="completed", discount=discount,
    )
    if offline:
        sale.offline_created = True
        sale.sync_id = offline["sync_id"]
        sale.sold_at = offline["sold_at"]
        sale.synced_at = datetime.now(UTC)
    db.add(sale); db.flush()

    subtotal = 0.0
    taxes_total = 0.0
    promo_discount = 0.0

    for idx, line in enumerate(lines):
        item_type = line["item_type"]
        item_id = line["item_id"]
        qty = float(line["quantity"])
        batch_id = line.get("batch_id")

        shortfall = 0.0
        if batch_id:
            picks = [{"batch_id": batch_id, "location_id": line.get("location_id") or _default_location(db, warehouse_id), "quantity": qty}]
        elif offline:
            picks, shortfall = _pick_offline(db, warehouse_id, item_type, item_id, qty)
        else:
            picks = pick_fefo(db, warehouse_id, item_type, item_id, qty)

        price_info = pricing_service.resolve_price(db, item_type, item_id)
        promo = pricing_service.active_promotion(db, item_type, item_id)
        unit_price = price_info["unit_price"]
        tax_rate = price_info["tax_rate"]
        client = (offline or {}).get("prices", [None] * len(lines))[idx] if offline else None
        if client is not None:
            if abs(float(client["unit_price"]) - unit_price) > 0.005:
                warnings.append(f"Prix hors ligne {float(client['unit_price']):.2f} HTG au lieu de {unit_price:.2f} HTG "
                                f"({_label(db, item_type, item_id)})")
            unit_price, tax_rate = float(client["unit_price"]), float(client.get("tax_rate") or 0)
        if shortfall > 1e-9:
            warnings.append(f"Stock insuffisant à la synchronisation : {shortfall:g} unité(s) de "
                            f"{_label(db, item_type, item_id)} non sorties du stock, à régulariser par inventaire")
            picks.append({"batch_id": _fallback_batch(db, warehouse_id, item_type, item_id), "location_id": None,
                          "quantity": shortfall, "no_stock": True})

        for pick in picks:
            q = pick["quantity"]
            if pick.get("no_stock"):
                line_total = unit_price * q
                subtotal += line_total
                taxes_total += line_total * tax_rate / 100
                db.add(PosSaleLine(sale_id=sale.id, item_type=item_type, item_id=item_id, batch_id=pick["batch_id"],
                                   quantity=q, unit_price=unit_price, tax_rate=tax_rate,
                                   line_total=line_total + line_total * tax_rate / 100))
                continue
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
            if client is None:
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

        if client is not None:
            promo_discount += float(client.get("discount") or 0)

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
            reference=p.get("reference"), provider=p.get("provider"),
            mobile_payment_id=p.get("mobile_payment_id"),
        ))
        if p.get("mobile_payment_id"):
            from app.services import mobile_money
            try:
                mobile_money.consume(db, p["mobile_payment_id"], amount=float(p["amount"]), sale_id=sale.id)
            except mobile_money.MobileMoneyError as err:
                raise ValueError(str(err)) from err
        elif p["method"] == "mobile" and offline:
            warnings.append("Paiement mobile saisi hors ligne (référence "
                            f"{p.get('reference') or 'non saisie'}) : à rapprocher du relevé MonCash / NatCash")
    sale.sync_warnings = warnings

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


def _label(db: Session, item_type: str, item_id) -> str:
    from app.models.product import Product
    it = db.get(Medication if item_type == "medication" else Product, item_id)
    return it.name if it else "article inconnu"


def _pick_offline(db: Session, warehouse_id, item_type: str, item_id, qty: float) -> tuple[list[dict], float]:
    """FEFO sur ce qui reste ; le manque éventuel est renvoyé au lieu de bloquer la vente."""
    try:
        return pick_fefo(db, warehouse_id, item_type, item_id, qty), 0.0
    except ValueError:
        pass
    from app.models.batch import Batch
    from app.models.stock import StockItem
    avail = float(db.scalar(
        select(func.coalesce(func.sum(StockItem.quantity - StockItem.reserved_quantity), 0))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(StockItem.warehouse_id == warehouse_id, StockItem.item_type == item_type, StockItem.item_id == item_id,
               StockItem.quantity > StockItem.reserved_quantity, Batch.status == "active",
               Batch.expiry_date >= date.today())) or 0)
    take = min(avail, qty)
    picks = pick_fefo(db, warehouse_id, item_type, item_id, take) if take > 1e-9 else []
    return picks, qty - take


def _fallback_batch(db: Session, warehouse_id, item_type: str, item_id):
    """Lot de rattachement d'une quantité vendue hors ligne sans stock restant : le dernier lot connu."""
    from app.models.batch import Batch
    from app.models.stock import StockItem
    bid = db.scalar(select(StockItem.batch_id).where(
        StockItem.warehouse_id == warehouse_id, StockItem.item_type == item_type, StockItem.item_id == item_id)
        .order_by(StockItem.updated_at.desc()).limit(1))
    bid = bid or db.scalar(select(Batch.id).where(Batch.item_type == item_type, Batch.item_id == item_id)
                           .order_by(Batch.expiry_date.desc()).limit(1))
    if not bid:
        raise ValueError(f"Aucun lot connu pour {_label(db, item_type, item_id)}")
    return bid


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
