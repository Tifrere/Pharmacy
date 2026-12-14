import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.pricing import PriceList, PriceListItem, Promotion
from app.models.user import User
from app.schemas.pricing import (
    PriceListCreate,
    PriceListItemIn,
    PriceListOut,
    PromotionCreate,
    PromotionOut,
)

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
    _: User = Depends(require_permission("pricing.write")),
):
    pl = db.get(PriceList, pl_id)
    if not pl or pl.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Liste de prix introuvable")
    item = PriceListItem(price_list_id=pl_id, **payload.model_dump())
    db.add(item); db.flush()
    return {"id": str(item.id), "price": float(item.price)}


@router.get("/price-lists", response_model=list[PriceListOut])
def list_price_lists(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pricing.read")),
):
    return db.scalars(select(PriceList).where(PriceList.deleted_at.is_(None))).all()


@router.post("/promotions", response_model=PromotionOut, status_code=201)
def create_promotion(
    payload: PromotionCreate, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pricing.write")),
):
    p = Promotion(**payload.model_dump())
    db.add(p); db.flush()
    return p


@router.get("/promotions", response_model=list[PromotionOut])
def list_promotions(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pricing.read")),
):
    return db.scalars(select(Promotion).where(Promotion.deleted_at.is_(None))).all()
