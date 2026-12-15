import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.medication import Medication
from app.models.pos import PosSale
from app.models.product import Product
from app.models.stock import StockItem
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.pos import PosSaleCreate, PosSaleOut
from app.services import cash_service, pos_service, pricing_service
from app.services.search import or_search

router = APIRouter(prefix="/pos", tags=["pos"])


@router.get("/sales", response_model=Page[PosSaleOut])
def list_sales(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(PosSale).where(PosSale.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(PosSale).where(PosSale.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(PosSale.status == status_filter)
        count_stmt = count_stmt.where(PosSale.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(PosSale.sold_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PosSaleOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/sales", response_model=PosSaleOut, status_code=201)
def create_sale(
    payload: PosSaleCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.write")),
):
    if payload.cash_session_id:
        try:
            session = cash_service.get_open_session(db, payload.cash_session_id)
        except cash_service.CashError as e:
            raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    try:
        sale = pos_service.create_sale(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id, cashier_id=user.id,
            lines=[l.model_dump() for l in payload.lines],
            payments=[p.model_dump() for p in payload.payments] if payload.payments else None,
            patient_id=payload.patient_id, customer_id=payload.customer_id,
            facility_id=payload.facility_id, discount=payload.discount,
            override_safety=payload.override_safety,
            override_reason=payload.override_reason,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    if payload.cash_session_id:
        sale.cash_session_id = session.id
        db.flush()

    log_action(db, user, "pos.sale.create", "pos_sale", str(sale.id),
               {"total": float(sale.total)})
    return sale


@router.get("/sales/{sale_id}", response_model=PosSaleOut)
def get_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    return s


@router.post("/sales/{sale_id}/void")
def void_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.refund")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    if s.status != "completed":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {s.status}")
    # (Note : remise en stock non implémentée ici — Phase 3+)
    s.status = "voided"
    log_action(db, user, "pos.sale.void", "pos_sale", str(s.id), {})
    return {"sale_id": str(s.id), "status": "voided"}


@router.get("/catalog")
def till_catalog(
    q: str = Query(..., min_length=1, max_length=100),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
):
    """Recherche pour l'écran de caisse : nom, code, DCI ou code-barres exact.

    Renvoie prix public, TVA, promotion active et stock disponible. Les médicaments
    réglementés ou sur ordonnance sont signalés : ils passent par le circuit Ordonnances.
    """
    term = q.strip()
    out = []
    for item_type, model, code_col, extra in (
        ("medication", Medication, Medication.code, (Medication.dci,)),
        ("product", Product, Product.sku, (Product.brand,)),
    ):
        cond = or_(model.barcode == term, or_search(term, model.name, code_col, *extra))
        items = db.scalars(
            select(model).where(model.deleted_at.is_(None), model.is_active.is_(True), cond)
            .order_by(model.name).limit(12)
        ).all()
        for it in items:
            stock_q = select(func.coalesce(func.sum(StockItem.quantity - StockItem.reserved_quantity), 0)).where(
                StockItem.item_type == item_type, StockItem.item_id == it.id)
            if warehouse_id:
                stock_q = stock_q.where(StockItem.warehouse_id == warehouse_id)
            price = pricing_service.resolve_price(db, item_type, it.id)
            promo = pricing_service.active_promotion(db, item_type, it.id)
            out.append({
                "item_type": item_type, "item_id": it.id, "name": it.name,
                "code": getattr(it, "code", None) or getattr(it, "sku", None),
                "barcode": it.barcode,
                "strength": getattr(it, "strength", None),
                "unit_price": price["unit_price"], "tax_rate": price["tax_rate"],
                "promotion": {"name": promo.name, "type": promo.discount_type,
                              "value": float(promo.discount_value)} if promo else None,
                "available": float(db.scalar(stock_q) or 0),
                "requires_prescription": bool(getattr(it, "requires_prescription", False)),
                "is_controlled": bool(getattr(it, "is_controlled", False)),
                "exact_barcode": it.barcode == term,
            })
    out.sort(key=lambda r: (not r["exact_barcode"], r["name"].lower()))
    return out[:20]
