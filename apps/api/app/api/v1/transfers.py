import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.transfer import Transfer, TransferLine
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.transfer import TransferCreate, TransferOut
from app.services import stock_service

router = APIRouter(prefix="/transfers", tags=["transfers"])


@router.get("", response_model=Page[TransferOut])
def list_transfers(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("transfers.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(Transfer).where(Transfer.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Transfer).where(Transfer.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(Transfer.status == status_filter)
        count_stmt = count_stmt.where(Transfer.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[TransferOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=TransferOut, status_code=201)
def create_transfer(
    payload: TransferCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("transfers.write")),
):
    if payload.from_warehouse_id == payload.to_warehouse_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source et destination identiques")
    t = Transfer(
        type=payload.type, from_warehouse_id=payload.from_warehouse_id,
        to_warehouse_id=payload.to_warehouse_id, status="draft",
        requested_by=user.id, notes=payload.notes,
    )
    db.add(t); db.flush()
    for line in payload.lines:
        db.add(TransferLine(transfer_id=t.id, **line.model_dump()))
    db.flush()
    log_action(db, user, "transfers.create", "transfer", str(t.id), {"type": payload.type})
    return t


@router.post("/{transfer_id}/ship", response_model=TransferOut)
def ship_transfer(
    transfer_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("transfers.write")),
):
    t = db.get(Transfer, transfer_id)
    if not t or t.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transfert introuvable")
    if t.status != "draft":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {t.status} incompatible")

    # Pour chaque ligne, sortir du warehouse source via FEFO si possible
    lines = db.scalars(select(TransferLine).where(TransferLine.transfer_id == t.id)).all()
    for line in lines:
        # On sort du stock source en FEFO (mais batch_id est déjà précisé → on prend ce lot)
        try:
            stock_service.apply_movement(
                db, user.tenant_id,
                warehouse_id=t.from_warehouse_id, location_id=None or _default_location(db, t.from_warehouse_id),
                item_type=line.item_type, item_id=line.item_id, batch_id=line.batch_id,
                movement_type="transfer_out", quantity=line.quantity,
                reference_type="transfer", reference_id=t.id,
                performed_by=user.id,
            )
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    t.status = "in_transit"
    t.shipped_at = datetime.utcnow()
    log_action(db, user, "transfers.ship", "transfer", str(t.id), {"lines": len(lines)})
    return t


@router.post("/{transfer_id}/receive", response_model=TransferOut)
def receive_transfer(
    transfer_id: uuid.UUID,
    payload: dict,  # {"location_id": "<uuid>", "lines": [{"line_id": ..., "quantity_received": ...}]}
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("transfers.write")),
):
    t = db.get(Transfer, transfer_id)
    if not t or t.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transfert introuvable")
    if t.status != "in_transit":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {t.status} incompatible")

    dest_location = payload.get("location_id")
    if not dest_location:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "location_id destination requis")
    received_lines = {str(x["line_id"]): x["quantity_received"] for x in payload.get("lines", [])}

    lines = db.scalars(select(TransferLine).where(TransferLine.transfer_id == t.id)).all()
    for line in lines:
        qty = received_lines.get(str(line.id), float(line.quantity))
        if qty <= 0:
            continue
        stock_service.apply_movement(
            db, user.tenant_id,
            warehouse_id=t.to_warehouse_id, location_id=dest_location,
            item_type=line.item_type, item_id=line.item_id, batch_id=line.batch_id,
            movement_type="transfer_in", quantity=qty,
            reference_type="transfer", reference_id=t.id,
            performed_by=user.id,
        )
        line.quantity_received = qty

    t.status = "received"
    t.received_at = datetime.utcnow()
    log_action(db, user, "transfers.receive", "transfer", str(t.id), {"lines": len(lines)})
    return t


def _default_location(db: Session, warehouse_id) -> uuid.UUID:
    """Récupère le premier emplacement actif de l'entrepôt."""
    from app.models.warehouse import WarehouseLocation, WarehouseZone
    row = db.execute(
        select(WarehouseLocation.id)
        .join(WarehouseZone, WarehouseZone.id == WarehouseLocation.zone_id)
        .where(WarehouseZone.warehouse_id == warehouse_id, WarehouseLocation.deleted_at.is_(None))
        .limit(1)
    ).scalar()
    if not row:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Aucun emplacement dans l'entrepôt source")
    return row
