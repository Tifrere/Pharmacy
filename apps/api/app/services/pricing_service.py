from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.medication import Medication
from app.models.pricing import PriceList, PriceListItem, Promotion
from app.models.product import Product


def local_today() -> date:
    """Date du jour à l'heure de la pharmacie (Haïti par défaut)."""
    return datetime.now(ZoneInfo(settings.PHARMACY_TIMEZONE)).date()


def _valid_on(model, today: date):
    return (
        or_(model.valid_from.is_(None), model.valid_from <= today),
        or_(model.valid_to.is_(None), model.valid_to >= today),
    )


def resolve_price(db: Session, item_type: str, item_id) -> dict:
    """Retourne {unit_price, tax_rate, source}.

    Priorité :
    1. PriceListItem actif dans la liste active (valid_from <= today <= valid_to)
    2. Sinon 0 (le vendeur devra saisir un prix manuel)
    """
    today = local_today()
    row = db.execute(
        select(PriceListItem, PriceList)
        .join(PriceList, PriceList.id == PriceListItem.price_list_id)
        .where(
            PriceList.is_active == True,  # noqa: E712
            PriceList.deleted_at.is_(None),
            *_valid_on(PriceList, today),
            PriceListItem.item_type == item_type,
            PriceListItem.item_id == item_id,
        )
        .order_by(PriceList.created_at.desc())
    ).first()
    if row:
        item, pl = row
        return {
            "unit_price": float(item.price),
            "tax_rate": float(item.tax_rate),
            "source": f"price_list:{pl.name}",
        }

    # fallback : tax_rate par défaut de l'item
    if item_type == "medication":
        m = db.get(Medication, item_id)
        return {"unit_price": 0.0,
                "tax_rate": float(m.default_tax_rate) if m else 0.0,
                "source": "default"}
    p = db.get(Product, item_id)
    return {"unit_price": 0.0,
            "tax_rate": float(p.default_tax_rate) if p else 0.0,
            "source": "default"}


def active_promotion(db: Session, item_type: str, item_id) -> Promotion | None:
    today = local_today()
    return db.scalar(
        select(Promotion).where(
            Promotion.is_active == True,  # noqa: E712
            Promotion.deleted_at.is_(None),
            Promotion.item_type == item_type,
            Promotion.item_id == item_id,
            *_valid_on(Promotion, today),
        ).order_by(Promotion.created_at.desc()).limit(1)
    )


def apply_discount(unit_price: float, qty: float, promo: Promotion | None) -> float:
    base = unit_price * qty
    if not promo:
        return 0.0
    if promo.discount_type == "percent":
        return round(base * float(promo.discount_value) / 100, 2)
    if promo.discount_type == "amount":
        return min(base, float(promo.discount_value) * qty)
    return 0.0
