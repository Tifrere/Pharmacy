"""Traçabilité fournisseur : de quel(s) distributeur(s) vient un article ?

Le fournisseur est porté par le lot (enregistré à la réception d'une commande d'achat,
ou renseigné sur un lot saisi à la main). Un article a donc autant de fournisseurs
que de distributeurs différents parmi ses lots.
"""
from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import HTTPException, status
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder
from app.models.stock import StockItem
from app.models.supplier import Supplier


def check_supplier(db: Session, supplier_id: uuid.UUID | None) -> None:
    """Le fournisseur doit exister dans la pharmacie courante (la RLS masque les autres)."""
    if supplier_id is None:
        return
    sup = db.get(Supplier, supplier_id)
    if not sup or sup.deleted_at is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Fournisseur inconnu")


def supplied_by(item_type: str, model, supplier_id: uuid.UUID):
    """Condition SQL : l'article a un lot de ce fournisseur, ou l'a comme fournisseur habituel."""
    return or_(
        model.default_supplier_id == supplier_id,
        exists().where(
            Batch.item_type == item_type,
            Batch.item_id == model.id,
            Batch.supplier_id == supplier_id,
            Batch.deleted_at.is_(None),
        ),
    )


def supplier_names(db: Session, ids: set) -> dict[uuid.UUID, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(db.execute(select(Supplier.id, Supplier.name).where(Supplier.id.in_(ids))).all())


def suppliers_for_items(db: Session, item_type: str, item_ids: list) -> dict[uuid.UUID, list[dict]]:
    """{item_id: [{id, name}, ...]} pour une page d'articles (une seule requête)."""
    if not item_ids:
        return {}
    rows = db.execute(
        select(Batch.item_id, Supplier.id, Supplier.name)
        .join(Supplier, Supplier.id == Batch.supplier_id)
        .where(Batch.item_type == item_type, Batch.item_id.in_(item_ids), Batch.deleted_at.is_(None))
        .distinct()
        .order_by(Batch.item_id, Supplier.name)
    ).all()
    out: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for item_id, sid, name in rows:
        out[item_id].append({"id": sid, "name": name})
    return out


def supplier_breakdown(db: Session, item_type: str, item_id: uuid.UUID) -> list[dict]:
    """Lots d'un article regroupés par fournisseur, avec stock restant et commande d'origine.

    Les lots sans fournisseur sont regroupés à la fin (supplier_id = None).
    """
    on_hand = (
        select(StockItem.batch_id, func.sum(StockItem.quantity).label("qty"))
        .group_by(StockItem.batch_id)
        .subquery()
    )
    origin = (
        select(
            GoodsReceiptLine.batch_id.label("batch_id"),
            func.min(PurchaseOrder.order_number).label("po_number"),
            func.min(GoodsReceipt.received_at).label("received_at"),
        )
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
        .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
        .group_by(GoodsReceiptLine.batch_id)
        .subquery()
    )
    rows = db.execute(
        select(Batch, Supplier.name, func.coalesce(on_hand.c.qty, 0), origin.c.po_number, origin.c.received_at)
        .outerjoin(Supplier, Supplier.id == Batch.supplier_id)
        .outerjoin(on_hand, on_hand.c.batch_id == Batch.id)
        .outerjoin(origin, origin.c.batch_id == Batch.id)
        .where(Batch.item_type == item_type, Batch.item_id == item_id, Batch.deleted_at.is_(None))
        .order_by(Supplier.name.asc().nullslast(), Batch.expiry_date)
    ).all()

    groups: dict[uuid.UUID | None, dict] = {}
    for b, sname, qty, po, received in rows:
        g = groups.setdefault(b.supplier_id, {
            "supplier_id": b.supplier_id, "supplier_name": sname,
            "lots_count": 0, "quantity_on_hand": 0.0, "last_received_at": None, "lots": [],
        })
        g["lots_count"] += 1
        g["quantity_on_hand"] += float(qty)
        if received and (g["last_received_at"] is None or received > g["last_received_at"]):
            g["last_received_at"] = received
        g["lots"].append({
            "batch_id": b.id, "lot_number": b.lot_number, "expiry_date": b.expiry_date,
            "status": b.status, "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None,
            "quantity_on_hand": float(qty), "purchase_order_number": po, "received_at": received,
        })
    return list(groups.values())
