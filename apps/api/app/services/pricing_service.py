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


# ------------------------------------------------------------ lectures groupées (listes, écran Prix)

def current_prices(db: Session, item_type: str, ids) -> dict:
    """Prix applicable aujourd'hui pour plusieurs articles : {item_id: {price, tax_rate, list_id, list_name}}.

    Même règle que resolve_price : liste active, valide aujourd'hui, la plus récente l'emporte.
    """
    ids = list(ids)
    if not ids:
        return {}
    today = local_today()
    rows = db.execute(
        select(PriceListItem.item_id, PriceListItem.price, PriceListItem.tax_rate, PriceList.id, PriceList.name)
        .join(PriceList, PriceList.id == PriceListItem.price_list_id)
        .where(PriceList.is_active == True,  # noqa: E712
               PriceList.deleted_at.is_(None), *_valid_on(PriceList, today),
               PriceListItem.item_type == item_type, PriceListItem.item_id.in_(ids))
        .order_by(PriceList.created_at.desc(), PriceListItem.updated_at.desc())
    ).all()
    out: dict = {}
    for item_id, price, tax, pl_id, pl_name in rows:
        out.setdefault(item_id, {"price": float(price), "tax_rate": float(tax),
                                 "list_id": pl_id, "list_name": pl_name})
    return out


def current_promotions(db: Session, item_type: str, ids) -> dict:
    ids = list(ids)
    if not ids:
        return {}
    today = local_today()
    rows = db.scalars(
        select(Promotion).where(
            Promotion.is_active == True,  # noqa: E712
            Promotion.deleted_at.is_(None), Promotion.item_type == item_type,
            Promotion.item_id.in_(ids), *_valid_on(Promotion, today),
        ).order_by(Promotion.created_at.desc())
    ).all()
    out: dict = {}
    for p in rows:
        out.setdefault(p.item_id, p)
    return out


def last_costs(db: Session, item_type: str, ids) -> dict:
    """Dernier coût d'achat connu (lot le plus récent ayant un coût)."""
    from app.models.batch import Batch

    ids = list(ids)
    if not ids:
        return {}
    rows = db.execute(
        select(Batch.item_id, Batch.unit_cost)
        .where(Batch.item_type == item_type, Batch.item_id.in_(ids), Batch.unit_cost.is_not(None))
        .order_by(Batch.created_at.desc())
    ).all()
    out: dict = {}
    for item_id, cost in rows:
        out.setdefault(item_id, float(cost))
    return out


def promo_price(price: float, promo: Promotion | None) -> float | None:
    if not promo:
        return None
    return round(price - apply_discount(price, 1, promo), 2)
