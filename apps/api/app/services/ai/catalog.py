"""Outils de lecture partagés par les assistants : recherche d'articles (disponibilité, prix)."""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.medication import Medication
from app.models.product import Product
from app.models.stock import StockItem
from app.services import pricing_service as ps
from app.services.search import or_search

STOPWORDS = {
    # français
    "avez", "vous", "est", "ce", "que", "qui", "pour", "avec", "dans", "une", "des", "les", "combien",
    "coute", "prix", "bonjour", "bonsoir", "merci", "stock", "disponible", "dispo", "boite", "boites",
    "comprime", "comprimes", "sirop", "cherche", "voudrais", "veux", "besoin", "acheter", "reserver",
    "mettre", "cote", "pouvez", "peux", "aussi", "encore", "quel", "quelle", "elle", "cette", "votre",
    # créole haïtien
    "eske", "genyen", "konbyen", "koute", "mwen", "bezwen", "bonjou", "bonswa", "mesi", "pou", "nou",
    "tanpri", "achte", "rezeve",
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", _norm(text))
    return [w for w in words if len(w) >= 4 and w not in STOPWORDS and not w.isdigit()]


def search_items(db: Session, query: str, limit: int = 6) -> list[dict]:
    """Articles correspondant à la recherche, avec disponibilité et prix TTC du jour (HTG)."""
    query = (query or "").strip()
    if not query:
        return []
    out: list[dict] = []
    for item_type, model, cols in (
        ("medication", Medication, (Medication.name, Medication.dci, Medication.code)),
        ("product", Product, (Product.name, Product.brand, Product.sku)),
    ):
        items = db.scalars(select(model).where(model.deleted_at.is_(None), model.is_active.is_(True),
                                               or_search(query, *cols))
                           .order_by(model.name).limit(limit)).all()
        if not items:
            continue
        ids = [i.id for i in items]
        prices = ps.current_prices(db, item_type, ids)
        promos = ps.current_promotions(db, item_type, ids)
        stock = dict(db.execute(
            select(StockItem.item_id, func.sum(StockItem.quantity - StockItem.reserved_quantity))
            .join(Batch, Batch.id == StockItem.batch_id)
            .where(StockItem.item_type == item_type, StockItem.item_id.in_(ids),
                   Batch.expiry_date >= ps.local_today(), Batch.status != "recalled")
            .group_by(StockItem.item_id)).all())
        for i in items:
            p = prices.get(i.id)
            promo = promos.get(i.id)
            unit = None
            if p:
                ht = ps.promo_price(p["price"], promo) if promo else p["price"]
                unit = round(ht * (1 + p["tax_rate"] / 100), 2)
            qty = float(stock.get(i.id) or 0)
            rx = bool(getattr(i, "requires_prescription", False))
            ctrl = bool(getattr(i, "is_controlled", False))
            out.append({
                "item_type": item_type, "item_id": str(i.id), "name": i.name,
                "detail": " ".join(x for x in (getattr(i, "strength", None), getattr(i, "form", None))
                                   if x and _norm(x).replace(" ", "") not in _norm(i.name).replace(" ", "")) or None,
                "availability": "en stock" if qty >= 5 else ("stock faible" if qty > 0 else "rupture"),
                "price_htg_ttc": unit,
                "promotion": promo.name if promo and p else None,
                "prescription_required": rx or ctrl,
                "regulated": ctrl,
            })
    return out[:limit]
