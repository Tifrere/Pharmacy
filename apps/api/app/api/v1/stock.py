import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.medication import Medication
from app.models.product import Product
from app.models.stock import StockItem, StockMovement
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.stock import StockItemOut, StockMovementCreate, StockMovementOut
from app.services import compliance_service, stock_service
from app.services.barcode import resolve_barcode
from app.services.fefo import pick_fefo

router = APIRouter(prefix="/stock", tags=["stock"])


@router.get("", response_model=Page[StockItemOut])
def list_stock(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
    warehouse_id: uuid.UUID | None = None,
    item_type: str | None = None,
    item_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(StockItem)
    count_stmt = select(func.count()).select_from(StockItem)
    if warehouse_id:
        stmt = stmt.where(StockItem.warehouse_id == warehouse_id)
        count_stmt = count_stmt.where(StockItem.warehouse_id == warehouse_id)
    if item_type:
        stmt = stmt.where(StockItem.item_type == item_type)
        count_stmt = count_stmt.where(StockItem.item_type == item_type)
    if item_id:
        stmt = stmt.where(StockItem.item_id == item_id)
        count_stmt = count_stmt.where(StockItem.item_id == item_id)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[StockItemOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/movements", response_model=StockMovementOut, status_code=201)
def create_movement(
    payload: StockMovementCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.write")),
):
    try:
        stock_service.apply_movement(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id, location_id=payload.location_id,
            item_type=payload.item_type, item_id=payload.item_id, batch_id=payload.batch_id,
            movement_type=payload.movement_type, quantity=payload.quantity,
            reference_type=payload.reference_type, reference_id=payload.reference_id,
            reason=payload.reason, performed_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    if payload.item_type == "medication":
        # Registre des réglementés : toute entrée/sortie manuelle y est écrite
        signed = stock_service._signed(payload.movement_type, float(payload.quantity))
        compliance_service.record(
            db, medication_id=payload.item_id, batch_id=payload.batch_id,
            direction="in" if signed > 0 else "out", quantity=abs(signed), performed_by=user.id,
            notes=f"Mouvement de stock ({payload.movement_type}){' : ' + payload.reason if payload.reason else ''}",
        )

    mv = db.scalar(select(StockMovement).order_by(StockMovement.performed_at.desc()).limit(1))
    log_action(db, user, "stock.movement", "stock_movement", str(mv.id),
               {"type": payload.movement_type, "qty": payload.quantity})
    return mv


@router.get("/movements", response_model=Page[StockMovementOut])
def list_movements(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
    item_type: str | None = None, item_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(StockMovement)
    count_stmt = select(func.count()).select_from(StockMovement)
    if item_type:
        stmt = stmt.where(StockMovement.item_type == item_type)
        count_stmt = count_stmt.where(StockMovement.item_type == item_type)
    if item_id:
        stmt = stmt.where(StockMovement.item_id == item_id)
        count_stmt = count_stmt.where(StockMovement.item_id == item_id)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(StockMovement.performed_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[StockMovementOut](items=items, total=total, page=page, size=size, pages=pages)


@router.get("/fefo-pick")
def fefo_pick(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
    warehouse_id: uuid.UUID = Query(...),
    item_type: str = Query(...),
    item_id: uuid.UUID = Query(...),
    quantity: float = Query(..., gt=0),
):
    try:
        return {"picks": pick_fefo(db, warehouse_id, item_type, item_id, quantity)}
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.get("/by-barcode")
def stock_by_barcode(
    code: str = Query(..., min_length=1, max_length=128),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Résout un code-barres scanné.

    Retourne { kind, ...payload }. Les kinds possibles :
    - location   : emplacement (warehouse_locations.barcode)
    - medication : médicament + stock agrégé + lots FEFO
    - product    : produit + stock agrégé + lots FEFO
    - batch      : lot précis + stock
    - unknown    : code non reconnu
    """
    result = resolve_barcode(db, code, warehouse_id=warehouse_id)
    return {"kind": result.kind, **result.payload}


@router.get("/by-item")
def stock_by_item(
    item_type: str = Query(..., pattern="^(medication|product)$"),
    item_id: uuid.UUID = Query(...),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Agrégat de stock pour un item : total, réservé, disponible, détail par lot FEFO."""
    from app.services.barcode import _item_payload
    code = name = None
    if item_type == "medication":
        m = db.get(Medication, item_id)
        if m and m.deleted_at is None:
            code, name = m.code, m.name
    else:
        p = db.get(Product, item_id)
        if p and p.deleted_at is None:
            code, name = p.sku, p.name
    return _item_payload(db, item_type, item_id, code, name, {}, warehouse_id=warehouse_id)


@router.get("/alerts/low-stock")
def low_stock_alerts(
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Raccourci : items sous leur reorder_level (même source que /reports/stockouts)."""
    from app.models.warehouse import Warehouse
    stmt = select(StockItem).where(
        StockItem.reorder_level.isnot(None),
        StockItem.quantity <= StockItem.reorder_level,
    )
    if warehouse_id:
        stmt = stmt.where(StockItem.warehouse_id == warehouse_id)
    items = db.scalars(stmt).all()
    out = []
    for s in items:
        wh = db.get(Warehouse, s.warehouse_id)
        out.append({
            "stock_item_id": str(s.id),
            "warehouse_id": str(s.warehouse_id),
            "warehouse_name": wh.name if wh else None,
            "item_type": s.item_type,
            "item_id": str(s.item_id),
            "batch_id": str(s.batch_id),
            "quantity": float(s.quantity),
            "reorder_level": float(s.reorder_level),
        })
    return {"count": len(out), "items": out}
