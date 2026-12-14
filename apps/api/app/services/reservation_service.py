"""Réservation de stock.

Invariants :
- StockItem.reserved_quantity == somme(quantités des StockReservation actives)
  pour ce StockItem.
- Une réservation active ne peut jamais dépasser (quantity - reserved_quantity)
  au moment de sa création (verrou pessimiste sur StockItem).
- Consommer une réservation = créer un mouvement 'out' + passer la réservation
  à 'consumed' + décrémenter reserved_quantity.
- Libérer = passer à 'released' + décrémenter reserved_quantity (pas de mouvement).
- Expirer = libérer avec status 'expired'.
"""
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.reservation import StockReservation
from app.models.stock import StockItem
from app.services import stock_service
from app.services.fefo import pick_fefo


def _now() -> datetime:
    return datetime.now(UTC)


def reserve(
    db: Session, tenant_id, *,
    warehouse_id, lines: list[dict],
    reference_type: str = "manual",
    reference_id: uuid.UUID | None = None,
    ttl_hours: int = 72,
    reason: str | None = None,
    reserved_by: uuid.UUID | None = None,
) -> list[StockReservation]:
    """Réserve du stock pour chaque ligne (FEFO si batch_id non précisé).

    Lève ValueError si stock insuffisant. Tout ou rien : si une ligne échoue,
    la transaction est annulée par l'appelant (rollback).
    """
    expires_at = _now() + timedelta(hours=ttl_hours)
    out: list[StockReservation] = []

    for line in lines:
        item_type = line["item_type"]
        item_id = line["item_id"]
        quantity = float(line["quantity"])
        batch_id = line.get("batch_id")

        if batch_id:
            # Lot précisé : on cible ce StockItem
            item = db.scalar(
                select(StockItem)
                .where(
                    StockItem.tenant_id == tenant_id,
                    StockItem.warehouse_id == warehouse_id,
                    StockItem.item_type == item_type,
                    StockItem.item_id == item_id,
                    StockItem.batch_id == batch_id,
                )
                .with_for_update()
            )
            if not item:
                raise ValueError(f"Aucun stock pour le lot {batch_id}")
            available = float(item.quantity) - float(item.reserved_quantity)
            if available < quantity:
                raise ValueError(
                    f"Stock insuffisant sur le lot : {available} dispo, {quantity} demandé"
                )
            picks = [{
                "stock_item_id": item.id,
                "batch_id": item.batch_id,
                "location_id": item.location_id,
                "quantity": quantity,
            }]
        else:
            picks = pick_fefo(db, warehouse_id, item_type, item_id, quantity)

        for pick in picks:
            item = db.scalar(
                select(StockItem)
                .where(StockItem.id == pick["stock_item_id"])
                .with_for_update()
            )
            if not item:
                raise ValueError("StockItem disparu entre-temps")
            available = float(item.quantity) - float(item.reserved_quantity)
            if available < pick["quantity"]:
                raise ValueError(f"Stock insuffisant (concurrence) sur {pick['stock_item_id']}")

            item.reserved_quantity = float(item.reserved_quantity) + pick["quantity"]

            res = StockReservation(
                tenant_id=tenant_id,
                stock_item_id=item.id,
                warehouse_id=item.warehouse_id,
                location_id=item.location_id,
                item_type=item_type,
                item_id=item_id,
                batch_id=item.batch_id,
                quantity=pick["quantity"],
                status="active",
                reference_type=reference_type,
                reference_id=reference_id,
                reason=reason,
                reserved_by=reserved_by,
                expires_at=expires_at,
            )
            db.add(res)
            out.append(res)

    db.flush()
    return out


def release(
    db: Session, tenant_id, *,
    reservation_id: uuid.UUID | None = None,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    reason: str | None = None,
    resolved_by: uuid.UUID | None = None,
    as_expired: bool = False,
) -> int:
    """Libère des réservations actives. Retourne le nombre libéré."""
    stmt = select(StockReservation).where(
        StockReservation.tenant_id == tenant_id,
        StockReservation.status == "active",
    )
    if reservation_id:
        stmt = stmt.where(StockReservation.id == reservation_id)
    elif reference_type and reference_id:
        stmt = stmt.where(
            StockReservation.reference_type == reference_type,
            StockReservation.reference_id == reference_id,
        )
    else:
        raise ValueError("reservation_id ou (reference_type + reference_id) requis")

    rows = db.scalars(stmt.with_for_update()).all()
    if not rows:
        return 0

    new_status = "expired" if as_expired else "released"
    for res in rows:
        item = db.scalar(
            select(StockItem).where(StockItem.id == res.stock_item_id).with_for_update()
        )
        if item:
            item.reserved_quantity = max(0.0, float(item.reserved_quantity) - float(res.quantity))
        res.status = new_status
        res.resolved_at = _now()
        res.resolved_by = resolved_by
        if reason:
            res.reason = (res.reason or "") + (f" | {reason}" if res.reason else reason)

    db.flush()
    return len(rows)


def consume(
    db: Session, tenant_id, *,
    reservation_id: uuid.UUID,
    moved_by: uuid.UUID | None = None,
) -> StockReservation:
    """Consomme une réservation : sort le stock (mouvement 'out') et clôture la réservation."""
    res = db.scalar(
        select(StockReservation)
        .where(
            StockReservation.tenant_id == tenant_id,
            StockReservation.id == reservation_id,
        )
        .with_for_update()
    )
    if not res:
        raise ValueError("Réservation introuvable")
    if res.status != "active":
        raise ValueError(f"Réservation déjà {res.status}")

    item = db.scalar(
        select(StockItem).where(StockItem.id == res.stock_item_id).with_for_update()
    )
    if not item:
        raise ValueError("StockItem introuvable")

    # Décrémente reserved puis crée le mouvement de sortie
    item.reserved_quantity = max(0.0, float(item.reserved_quantity) - float(res.quantity))

    stock_service.apply_movement(
        db, tenant_id,
        warehouse_id=res.warehouse_id, location_id=res.location_id,
        item_type=res.item_type, item_id=res.item_id, batch_id=res.batch_id,
        movement_type="out", quantity=float(res.quantity),
        reference_type=res.reference_type or "reservation",
        reference_id=res.reference_id or res.id,
        reason=f"Consommation réservation {res.id}",
        performed_by=moved_by,
    )

    res.status = "consumed"
    res.resolved_at = _now()
    res.resolved_by = moved_by
    db.flush()
    return res


def expire_due(db: Session, tenant_id) -> int:
    """Expire toutes les réservations actives dont expires_at <= maintenant."""
    now = _now()
    due = db.scalars(
        select(StockReservation).where(
            StockReservation.tenant_id == tenant_id,
            StockReservation.status == "active",
            StockReservation.expires_at.isnot(None),
            StockReservation.expires_at <= now,
        )
    ).all()
    if not due:
        return 0
    count = 0
    for res in due:
        item = db.scalar(
            select(StockItem).where(StockItem.id == res.stock_item_id).with_for_update()
        )
        if item:
            item.reserved_quantity = max(0.0, float(item.reserved_quantity) - float(res.quantity))
        res.status = "expired"
        res.resolved_at = now
        count += 1
    db.flush()
    return count


def consume_by_reference(
    db: Session, tenant_id, *,
    reference_type: str,
    reference_id: uuid.UUID,
    moved_by: uuid.UUID | None = None,
) -> tuple[int, float, list[uuid.UUID]]:
    """Consomme toutes les réservations actives d'une référence métier.

    Retourne (nombre_consommées, quantité_totale, ids des réservations).
    Tout ou rien : si une consommation échoue, l'appelant rollback.
    """
    rows = db.scalars(
        select(StockReservation)
        .where(
            StockReservation.tenant_id == tenant_id,
            StockReservation.status == "active",
            StockReservation.reference_type == reference_type,
            StockReservation.reference_id == reference_id,
        )
        .with_for_update()
    ).all()
    if not rows:
        return 0, 0.0, []

    consumed_ids: list[uuid.UUID] = []
    total = 0.0
    for res in rows:
        consume(db, tenant_id, reservation_id=res.id, moved_by=moved_by)
        consumed_ids.append(res.id)
        total += float(res.quantity)
    db.flush()
    return len(consumed_ids), total, consumed_ids
