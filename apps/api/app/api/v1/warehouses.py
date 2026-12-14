import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.user import User
from app.models.warehouse import Warehouse, WarehouseLocation, WarehouseZone
from app.schemas.pagination import Page
from app.schemas.warehouse import (
    LocationCreate,
    LocationOut,
    WarehouseCreate,
    WarehouseOut,
    WarehouseUpdate,
    ZoneCreate,
    ZoneOut,
)

router = APIRouter(prefix="/warehouses", tags=["warehouses"])


@router.get("", response_model=Page[WarehouseOut])
def list_warehouses(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("warehouses.read")),
    q: str | None = None,
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(Warehouse).where(Warehouse.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Warehouse).where(Warehouse.deleted_at.is_(None))
    if q:
        stmt = stmt.where(Warehouse.name.ilike(f"%{q}%"))
        count_stmt = count_stmt.where(Warehouse.name.ilike(f"%{q}%"))
    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.order_by(Warehouse.name).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[WarehouseOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=WarehouseOut, status_code=201)
def create_warehouse(
    payload: WarehouseCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("warehouses.write")),
):
    obj = Warehouse(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit : {e.orig}")
    log_action(db, user, "warehouses.create", "warehouse", str(obj.id), payload.model_dump())
    return obj


@router.get("/{warehouse_id}", response_model=WarehouseOut)
def get_warehouse(
    warehouse_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("warehouses.read")),
):
    obj = db.get(Warehouse, warehouse_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entrepôt introuvable")
    return obj


@router.patch("/{warehouse_id}", response_model=WarehouseOut)
def update_warehouse(
    warehouse_id: uuid.UUID, payload: WarehouseUpdate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("warehouses.write")),
):
    obj = db.get(Warehouse, warehouse_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entrepôt introuvable")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    log_action(db, user, "warehouses.update", "warehouse", str(obj.id), changes)
    return obj


@router.delete("/{warehouse_id}", status_code=204)
def delete_warehouse(
    warehouse_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("warehouses.write")),
):
    obj = db.get(Warehouse, warehouse_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entrepôt introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "warehouses.delete", "warehouse", str(obj.id), {})
    return None


@router.post("/{warehouse_id}/zones", response_model=ZoneOut, status_code=201)
def create_zone(
    warehouse_id: uuid.UUID, payload: ZoneCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("warehouses.write")),
):
    wh = db.get(Warehouse, warehouse_id)
    if not wh or wh.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entrepôt introuvable")
    obj = WarehouseZone(warehouse_id=warehouse_id, **payload.model_dump(exclude={"warehouse_id"}))
    db.add(obj); db.flush()
    log_action(db, user, "warehouses.zone.create", "warehouse_zone", str(obj.id), payload.model_dump())
    return obj


@router.post("/zones/{zone_id}/locations", response_model=LocationOut, status_code=201)
def create_location(
    zone_id: uuid.UUID, payload: LocationCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("warehouses.write")),
):
    zone = db.get(WarehouseZone, zone_id)
    if not zone or zone.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zone introuvable")
    obj = WarehouseLocation(zone_id=zone_id, **payload.model_dump(exclude={"zone_id"}))
    db.add(obj); db.flush()
    log_action(db, user, "warehouses.location.create", "warehouse_location", str(obj.id), payload.model_dump())
    return obj


@router.get("/zones/{zone_id}/locations", response_model=list[LocationOut])
def list_locations(
    zone_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("warehouses.read")),
):
    items = db.scalars(
        select(WarehouseLocation).where(
            WarehouseLocation.zone_id == zone_id, WarehouseLocation.deleted_at.is_(None)
        )
    ).all()
    return items
