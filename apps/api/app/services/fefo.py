"""FEFO (First Expired First Out) : choisit les lots par date de péremption croissante."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.stock import StockItem


def pick_fefo(
    db: Session,
    warehouse_id,
    item_type: str,
    item_id,
    quantity: float,
    *,
    today: date | None = None,
) -> list[dict]:
    """Retourne une liste de {stock_item_id, batch_id, location_id, quantity, expiry_date}
    couvrant `quantity` en FEFO. Lève ValueError si stock insuffisant.

    Ne modifie pas la DB — l'appelant applique les mouvements.
    """
    today = today or date.today()
    stmt = (
        select(StockItem, Batch)
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(
            StockItem.tenant_id == StockItem.tenant_id,  # RLS filtre déjà
            StockItem.warehouse_id == warehouse_id,
            StockItem.item_type == item_type,
            StockItem.item_id == item_id,
            StockItem.quantity > StockItem.reserved_quantity,
            Batch.status == "active",
            Batch.expiry_date >= today,
        )
        .order_by(Batch.expiry_date.asc(), StockItem.id.asc())
    )
    rows = db.execute(stmt).all()

    remaining = quantity
    picks: list[dict] = []
    for stock, batch in rows:
        available = float(stock.quantity) - float(stock.reserved_quantity)
        if available <= 0:
            continue
        take = min(available, remaining)
        picks.append({
            "stock_item_id": stock.id,
            "batch_id": batch.id,
            "location_id": stock.location_id,
            "quantity": take,
            "expiry_date": batch.expiry_date,
        })
        remaining -= take
        if remaining <= 1e-9:
            break

    if remaining > 1e-6:
        raise ValueError(f"Stock insuffisant : manque {remaining} unités en FEFO")
    return picks
