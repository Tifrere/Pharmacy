import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.return_disposal import Disposal, Return, ReturnLine
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.return_disposal import DisposalCreate, DisposalOut, ReturnCreate, ReturnOut
from app.services import stock_service

router = APIRouter(prefix="/returns", tags=["returns"])


@router.get("", response_model=Page[ReturnOut])
def list_returns(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("returns.read")),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(Return).where(Return.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Return).where(Return.deleted_at.is_(None))
    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[ReturnOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=ReturnOut, status_code=201)
def create_return(
    payload: ReturnCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("returns.write")),
):
    r = Return(source_type=payload.source_type, source_id=payload.source_id,
               reason=payload.reason, status="pending", notes=payload.notes)
    db.add(r); db.flush()
    for line in payload.lines:
        db.add(ReturnLine(return_id=r.id, **line.model_dump()))
    db.flush()
    log_action(db, user, "returns.create", "return", str(r.id), {"lines": len(payload.lines)})
    return r


@router.post("/{return_id}/process")
def process_return(
    return_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("returns.process")),
):
    r = db.get(Return, return_id)
    if not r or r.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Retour introuvable")
    if r.status != "pending":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {r.status} incompatible")

    lines = db.scalars(select(ReturnLine).where(ReturnLine.return_id == r.id)).all()
    for line in lines:
        # Un retour de médicament réglementé ne peut jamais être remis en stock
        from app.models.medication import Medication
        is_controlled = False
        if line.item_type == "medication":
            med = db.get(Medication, line.item_id)
            is_controlled = bool(med and med.is_controlled)

        if line.disposition == "restock" and not is_controlled:
            # créditer via un mouvement "return"
            # On suppose un entrepôt de retour par défaut : on réutilise l'emplacement source du lot
            from app.models.stock import StockItem
            stock_row = db.scalar(
                select(StockItem).where(StockItem.batch_id == line.batch_id).limit(1)
            )
            if stock_row:
                stock_service.apply_movement(
                    db, user.tenant_id,
                    warehouse_id=stock_row.warehouse_id, location_id=stock_row.location_id,
                    item_type=line.item_type, item_id=line.item_id, batch_id=line.batch_id,
                    movement_type="return", quantity=line.quantity,
                    reference_type="return", reference_id=r.id,
                    performed_by=user.id,
                )
        # sinon : rien (quarantine/dispose → pas de mouvement, à traiter par Disposal)

    r.status = "processed"
    r.processed_at = datetime.utcnow()
    r.processed_by = user.id
    log_action(db, user, "returns.process", "return", str(r.id), {"lines": len(lines)})
    return {"return_id": str(r.id), "status": r.status}


@router.post("/disposals", response_model=DisposalOut, status_code=201)
def create_disposal(
    payload: DisposalCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("returns.process")),
):
    d = Disposal(
        batch_id=payload.batch_id, warehouse_id=payload.warehouse_id,
        quantity=payload.quantity, reason=payload.reason, method=payload.method,
        disposed_at=datetime.utcnow(), disposed_by=user.id,
        witness_by=payload.witness_by,
    )
    db.add(d); db.flush()
    stock_service.apply_movement(
        db, user.tenant_id,
        warehouse_id=payload.warehouse_id, location_id=None or _default_loc(db, payload.warehouse_id),
        item_type="medication" if _is_med(db, payload.batch_id) else "product",
        item_id=None or _batch_item(db, payload.batch_id),
        batch_id=payload.batch_id, movement_type="disposal", quantity=payload.quantity,
        reference_type="disposal", reference_id=d.id,
        reason=f"{payload.reason} ({payload.method})", performed_by=user.id,
    )
    log_action(db, user, "returns.disposal", "disposal", str(d.id), payload.model_dump())
    return d


def _default_loc(db: Session, warehouse_id) -> uuid.UUID:
    from app.models.warehouse import WarehouseLocation, WarehouseZone
    row = db.execute(
        select(WarehouseLocation.id)
        .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
        .where(WarehouseZone.warehouse_id == warehouse_id, WarehouseLocation.deleted_at.is_(None))
        .limit(1)
    ).scalar()
    if not row:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Aucun emplacement dans l'entrepôt")
    return row


def _is_med(db, batch_id) -> bool:
    from app.models.batch import Batch
    b = db.get(Batch, batch_id)
    return bool(b and b.item_type == "medication")


def _batch_item(db, batch_id):
    from app.models.batch import Batch
    b = db.get(Batch, batch_id)
    return b.item_id
