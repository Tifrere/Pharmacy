"""Résolution d'un code-barres scanné.

Un scan peut correspondre à :
- un emplacement (warehouse_locations.barcode)
- un médicament (medications.barcode)
- un produit (products.barcode)
- un lot (batch.lot_number) — scan optionnel du lot physique

Priorité : emplacement > médicament > produit > lot.
Retourne un objet discriminé {kind, ...} + le contexte utile au POS/picking.
"""
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.medication import Medication
from app.models.product import Product
from app.models.stock import StockItem
from app.models.warehouse import Warehouse, WarehouseLocation, WarehouseZone


@dataclass
class ScanResult:
    kind: Literal["location", "medication", "product", "batch", "unknown"]
    payload: dict


def resolve_barcode(db: Session, code: str, warehouse_id=None) -> ScanResult:
    code = (code or "").strip()
    if not code:
        return ScanResult(kind="unknown", payload={})

    # 1. Emplacement
    loc = db.scalar(
        select(WarehouseLocation).where(
            WarehouseLocation.barcode == code,
            WarehouseLocation.deleted_at.is_(None),
        )
    )
    if loc:
        zone = db.get(WarehouseZone, loc.zone_id)
        wh = db.get(Warehouse, zone.warehouse_id) if zone else None
        return ScanResult(kind="location", payload={
            "location_id": str(loc.id),
            "location_code": loc.code,
            "location_name": loc.name,
            "is_blocked": loc.is_blocked,
            "zone_id": str(loc.zone_id),
            "zone_name": zone.name if zone else None,
            "warehouse_id": str(wh.id) if wh else None,
            "warehouse_name": wh.name if wh else None,
        })

    # 2. Médicament
    med = db.scalar(
        select(Medication).where(
            Medication.barcode == code,
            Medication.deleted_at.is_(None),
        )
    )
    if med:
        return ScanResult(kind="medication", payload=_item_payload(
            db, "medication", med.id, med.code, med.name,
            extra={"dci": med.dci, "form": med.form, "strength": med.strength,
                   "requires_prescription": med.requires_prescription,
                   "is_controlled": med.is_controlled},
            warehouse_id=warehouse_id,
        ))

    # 3. Produit
    prod = db.scalar(
        select(Product).where(
            Product.barcode == code,
            Product.deleted_at.is_(None),
        )
    )
    if prod:
        return ScanResult(kind="product", payload=_item_payload(
            db, "product", prod.id, prod.sku, prod.name,
            extra={"category": prod.category, "brand": prod.brand},
            warehouse_id=warehouse_id,
        ))

    # 4. Lot (scan du lot physique)
    batch = db.scalar(
        select(Batch).where(
            Batch.lot_number == code,
            Batch.deleted_at.is_(None),
        ).limit(1)
    )
    if batch:
        return ScanResult(kind="batch", payload=_item_payload(
            db, batch.item_type, batch.item_id, None, None,
            extra={"lot_number": batch.lot_number,
                   "expiry_date": batch.expiry_date.isoformat(),
                   "batch_status": batch.status},
            warehouse_id=warehouse_id, batch_id=batch.id,
        ))

    return ScanResult(kind="unknown", payload={"code": code})


def _item_payload(db: Session, item_type, item_id, code, name,
                  extra: dict, warehouse_id=None, batch_id=None) -> dict:
    """Agrège le stock disponible d'un item (tous entrepôts ou filtré)."""
    stmt = select(StockItem).where(
        StockItem.item_type == item_type,
        StockItem.item_id == item_id,
    )
    if warehouse_id:
        stmt = stmt.where(StockItem.warehouse_id == warehouse_id)
    if batch_id:
        stmt = stmt.where(StockItem.batch_id == batch_id)
    rows = db.scalars(stmt).all()

    total = sum(float(r.quantity) for r in rows)
    reserved = sum(float(r.reserved_quantity) for r in rows)
    available = total - reserved

    # Détail par lot (FEFO order) avec localisation
    by_lot: dict[str, dict] = {}
    for r in rows:
        b = db.get(Batch, r.batch_id)
        wh = db.get(Warehouse, r.warehouse_id)
        loc = db.get(WarehouseLocation, r.location_id)
        key = str(r.batch_id)
        entry = by_lot.setdefault(key, {
            "batch_id": key,
            "lot_number": b.lot_number if b else None,
            "expiry_date": b.expiry_date.isoformat() if b else None,
            "batch_status": b.status if b else None,
            "total_quantity": 0.0,
            "locations": [],
        })
        entry["total_quantity"] += float(r.quantity)
        entry["locations"].append({
            "stock_item_id": str(r.id),
            "warehouse_id": str(r.warehouse_id),
            "warehouse_name": wh.name if wh else None,
            "location_id": str(r.location_id),
            "location_code": loc.code if loc else None,
            "quantity": float(r.quantity),
            "reserved_quantity": float(r.reserved_quantity),
        })

    lots = sorted(by_lot.values(), key=lambda x: (x["expiry_date"] or "9999-12-31"))

    payload = {
        "item_type": item_type,
        "item_id": str(item_id),
        "code": code,
        "name": name,
        "total_quantity": total,
        "reserved_quantity": reserved,
        "available_quantity": available,
        "lots": lots,
    }
    payload.update(extra)
    return payload
