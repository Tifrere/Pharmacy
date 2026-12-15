import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.medication import Medication
from app.models.pricing import PriceList, PriceListItem, Promotion
from app.models.product import Product
from app.models.user import User
from app.schemas.pricing import (
    CoefficientIn,
    PriceListCreate,
    PriceListDetail,
    PriceListItemIn,
    PriceListOut,
    PriceListUpdate,
    PromotionCreate,
    PromotionOut,
    PromotionUpdate,
)
from app.services import pricing_service as ps
from app.services.search import or_search

router = APIRouter(prefix="/pricing", tags=["pricing"])


@router.post("/price-lists", response_model=PriceListOut, status_code=201)
def create_price_list(
    payload: PriceListCreate, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pricing.write")),
):
    pl = PriceList(**payload.model_dump())
    db.add(pl); db.flush()
    return pl


@router.post("/price-lists/{pl_id}/items", status_code=201)
def add_price_list_item(
    pl_id: uuid.UUID, payload: PriceListItemIn, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pricing.write")),
):
    pl = db.get(PriceList, pl_id)
    if not pl or pl.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Liste de prix introuvable")
    item = _upsert(db, pl, payload.item_type, payload.item_id, payload.price, payload.tax_rate, payload.margin_pct)
    log_action(db, user, "pricing.item.set", "price_list", str(pl.id),
               {"item_type": payload.item_type, "item_id": str(payload.item_id), "price": payload.price,
                "tax_rate": payload.tax_rate})
    return {"id": str(item.id), "price": float(item.price), "tax_rate": float(item.tax_rate),
            "margin_pct": float(item.margin_pct)}




@router.post("/promotions", response_model=PromotionOut, status_code=201)
def create_promotion(
    payload: PromotionCreate, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pricing.write")),
):
    p = Promotion(**payload.model_dump())
    db.add(p); db.flush()
    return p




# ---------------------------------------------------------------- écran Prix

ITEM_MODELS = {"medication": Medication, "product": Product}


def _get_list(db: Session, pl_id: uuid.UUID) -> PriceList:
    pl = db.get(PriceList, pl_id)
    if not pl or pl.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Liste de prix introuvable")
    return pl


def _margin(price: float, cost: float | None) -> float:
    return round((price - cost) / price * 100, 2) if cost is not None and price > 0 else 0


def _upsert(db: Session, pl: PriceList, item_type: str, item_id, price: float, tax_rate: float | None,
            margin_pct: float | None = None) -> PriceListItem:
    """Un seul prix par article et par liste : une nouvelle saisie remplace l'ancienne."""
    model = ITEM_MODELS[item_type]
    it = db.get(model, item_id)
    if not it or it.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    cost = ps.last_costs(db, item_type, [item_id]).get(item_id)
    row = db.scalar(select(PriceListItem).where(PriceListItem.price_list_id == pl.id,
                                                PriceListItem.item_type == item_type,
                                                PriceListItem.item_id == item_id))
    if tax_rate is None:
        tax_rate = float(row.tax_rate) if row else float(it.default_tax_rate or 0)
    margin = _margin(price, cost) if cost is not None else (margin_pct or 0)
    if row:
        row.price, row.tax_rate, row.margin_pct = price, tax_rate, margin
    else:
        row = PriceListItem(price_list_id=pl.id, item_type=item_type, item_id=item_id, price=price,
                            tax_rate=tax_rate, margin_pct=margin)
        db.add(row)
    db.flush()
    return row


def _detail(db: Session, pl: PriceList, counts: dict) -> PriceListDetail:
    today = ps.local_today()
    valid = pl.is_active and (pl.valid_from is None or pl.valid_from <= today) and \
        (pl.valid_to is None or pl.valid_to >= today)
    return PriceListDetail(id=pl.id, name=pl.name, valid_from=pl.valid_from, valid_to=pl.valid_to,
                           is_active=pl.is_active, item_count=counts.get(pl.id, 0), is_valid_today=valid)


@router.get("/price-lists", response_model=list[PriceListDetail])
def list_price_lists(db: Session = Depends(tenant_db), _: User = Depends(require_permission("pricing.read"))):
    lists = db.scalars(select(PriceList).where(PriceList.deleted_at.is_(None))
                       .order_by(PriceList.created_at.desc())).all()
    counts = dict(db.execute(select(PriceListItem.price_list_id, func.count())
                             .join(PriceList, PriceList.id == PriceListItem.price_list_id)
                             .group_by(PriceListItem.price_list_id)).all())
    return [_detail(db, pl, counts) for pl in lists]


@router.patch("/price-lists/{pl_id}", response_model=PriceListDetail)
def update_price_list(pl_id: uuid.UUID, payload: PriceListUpdate, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("pricing.write"))):
    pl = _get_list(db, pl_id)
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(pl, k, v)
    if pl.valid_from and pl.valid_to and pl.valid_to < pl.valid_from:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "La date de fin précède la date de début")
    db.flush()
    log_action(db, user, "pricing.list.update", "price_list", str(pl.id),
               {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in data.items()})
    n = db.scalar(select(func.count()).select_from(PriceListItem).where(PriceListItem.price_list_id == pl.id)) or 0
    return _detail(db, pl, {pl.id: n})


@router.delete("/price-lists/{pl_id}", status_code=204)
def delete_price_list(pl_id: uuid.UUID, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("pricing.write"))):
    pl = _get_list(db, pl_id)
    pl.deleted_at = datetime.now(UTC)
    pl.is_active = False
    log_action(db, user, "pricing.list.delete", "price_list", str(pl.id), {"name": pl.name})


@router.delete("/price-lists/{pl_id}/items/{item_type}/{item_id}", status_code=204)
def remove_price(pl_id: uuid.UUID, item_type: str, item_id: uuid.UUID, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("pricing.write"))):
    pl = _get_list(db, pl_id)
    row = db.scalar(select(PriceListItem).where(PriceListItem.price_list_id == pl.id,
                                                PriceListItem.item_type == item_type,
                                                PriceListItem.item_id == item_id))
    if row:
        db.delete(row)
        log_action(db, user, "pricing.item.remove", "price_list", str(pl.id),
                   {"item_type": item_type, "item_id": str(item_id)})


@router.get("/price-lists/{pl_id}/grid")
def price_grid(
    pl_id: uuid.UUID, db: Session = Depends(tenant_db), _: User = Depends(require_permission("pricing.read")),
    item_type: str = Query("medication", pattern="^(medication|product)$"),
    q: str | None = None, missing: bool = False,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    """Tous les articles du type demandé, avec leur prix dans cette liste (ou vide), le dernier coût
    d'achat, la marge, le prix réellement appliqué aujourd'hui et la promotion en cours."""
    pl = _get_list(db, pl_id)
    model = ITEM_MODELS[item_type]
    priced = select(PriceListItem.item_id).where(PriceListItem.price_list_id == pl.id,
                                                 PriceListItem.item_type == item_type)
    base = select(model).where(model.deleted_at.is_(None))
    if q:
        cols = (Medication.name, Medication.dci, Medication.code, Medication.barcode) if item_type == "medication" \
            else (Product.name, Product.sku, Product.barcode, Product.brand)
        base = base.where(or_search(q, *cols))
    if missing:
        base = base.where(model.id.not_in(priced))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    missing_total = db.scalar(select(func.count()).select_from(
        select(model.id).where(model.deleted_at.is_(None), model.id.not_in(priced)).subquery())) or 0
    items = db.scalars(base.order_by(model.name, model.id).offset((page - 1) * size).limit(size)).all()
    ids = [i.id for i in items]
    own = {r.item_id: r for r in db.scalars(select(PriceListItem).where(
        PriceListItem.price_list_id == pl.id, PriceListItem.item_type == item_type,
        PriceListItem.item_id.in_(ids)))} if ids else {}
    costs = ps.last_costs(db, item_type, ids)
    eff = ps.current_prices(db, item_type, ids)
    promos = ps.current_promotions(db, item_type, ids)
    rows = []
    for i in items:
        r = own.get(i.id)
        cost = costs.get(i.id)
        e = eff.get(i.id)
        pr = promos.get(i.id)
        rows.append({
            "item_type": item_type, "item_id": str(i.id), "name": i.name, "code": getattr(i, "code", None) or getattr(i, "sku", None),
            "detail": (" ".join(x for x in (getattr(i, "strength", None), getattr(i, "form", None)) if x)
                       if item_type == "medication" else getattr(i, "brand", None)),
            "requires_prescription": bool(getattr(i, "requires_prescription", False) or getattr(i, "is_controlled", False)),
            "price": float(r.price) if r else None,
            "tax_rate": float(r.tax_rate) if r else float(i.default_tax_rate or 0),
            "last_cost": cost,
            "margin_pct": _margin(float(r.price), cost) if r and cost is not None else None,
            "applied_price": e["price"] if e else None,
            "applied_list": e["list_name"] if e else None,
            "applied_from_other_list": bool(e and e["list_id"] != pl.id),
            "promotion": ({"id": str(pr.id), "name": pr.name, "type": pr.discount_type,
                           "value": float(pr.discount_value),
                           "price_after": ps.promo_price(e["price"], pr) if e else None} if pr else None),
        })
    return {"items": rows, "total": total, "page": page, "size": size,
            "pages": (total + size - 1) // size, "missing_total": missing_total}


@router.post("/price-lists/{pl_id}/apply-coefficient")
def apply_coefficient(pl_id: uuid.UUID, payload: CoefficientIn, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("pricing.write"))):
    """Prix = dernier coût d'achat × coefficient, arrondi. Sans coût connu, l'article est ignoré."""
    pl = _get_list(db, pl_id)
    types = [payload.item_type] if payload.item_type else list(ITEM_MODELS)
    done = skipped = 0
    for t in types:
        model = ITEM_MODELS[t]
        ids = list(db.scalars(select(model.id).where(model.deleted_at.is_(None))))
        if payload.only_missing:
            have = set(db.scalars(select(PriceListItem.item_id).where(
                PriceListItem.price_list_id == pl.id, PriceListItem.item_type == t)))
            ids = [i for i in ids if i not in have]
        costs = ps.last_costs(db, t, ids)
        for i in ids:
            c = costs.get(i)
            if c is None or c <= 0:
                skipped += 1
                continue
            p = c * payload.coefficient
            if payload.rounding:
                p = max(payload.rounding, round(p / payload.rounding) * payload.rounding)
            _upsert(db, pl, t, i, round(p, 2), None)
            done += 1
    log_action(db, user, "pricing.list.coefficient", "price_list", str(pl.id),
               {**payload.model_dump(), "updated": done, "skipped": skipped})
    return {"updated": done, "skipped_without_cost": skipped}


@router.get("/promotions")
def list_promotions(db: Session = Depends(tenant_db), _: User = Depends(require_permission("pricing.read")),
                    include_inactive: bool = True):
    stmt = select(Promotion).where(Promotion.deleted_at.is_(None)).order_by(Promotion.created_at.desc())
    if not include_inactive:
        stmt = stmt.where(Promotion.is_active.is_(True))
    promos = db.scalars(stmt).all()
    names = {}
    for t, model in ITEM_MODELS.items():
        ids = [p.item_id for p in promos if p.item_type == t]
        if ids:
            names.update({(t, i): n for i, n in db.execute(select(model.id, model.name).where(model.id.in_(ids)))})
    today = ps.local_today()
    out = []
    for p in promos:
        running = p.is_active and (p.valid_from is None or p.valid_from <= today) and \
            (p.valid_to is None or p.valid_to >= today)
        out.append({**PromotionOut.model_validate(p).model_dump(mode="json"),
                    "item_name": names.get((p.item_type, p.item_id)),
                    "valid_from": p.valid_from.isoformat() if p.valid_from else None,
                    "valid_to": p.valid_to.isoformat() if p.valid_to else None,
                    "running": running})
    return out


@router.patch("/promotions/{promo_id}", response_model=PromotionOut)
def update_promotion(promo_id: uuid.UUID, payload: PromotionUpdate, db: Session = Depends(tenant_db),
                     user: User = Depends(require_permission("pricing.write"))):
    p = db.get(Promotion, promo_id)
    if not p or p.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Promotion introuvable")
    p.is_active = payload.is_active
    db.flush()
    log_action(db, user, "pricing.promotion.update", "promotion", str(p.id), payload.model_dump())
    return p
