import uuid
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.reservation import StockReservation
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.reservation import (
    ConsumeByReferenceOut,
    ConsumeByReferenceRequest,
    ConsumeRequest,
    ReferenceReservationsOut,
    ReleaseRequest,
    ReservationOut,
    ReserveRequest,
    ReserveResponse,
)
from app.services import reservation_service

router = APIRouter(prefix="/stock", tags=["stock-reservations"])


@router.post("/reserve", response_model=ReserveResponse, status_code=201)
def reserve_stock(
    payload: ReserveRequest,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.reserve")),
):
    try:
        reservations = reservation_service.reserve(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id,
            lines=[l.model_dump() for l in payload.lines],
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            ttl_hours=payload.ttl_hours,
            reason=payload.reason,
            reserved_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    total = sum(float(r.quantity) for r in reservations)
    log_action(db, user, "stock.reserve", "stock_reservation", None, {
        "count": len(reservations), "total_quantity": total,
        "reference_type": payload.reference_type,
        "reference_id": str(payload.reference_id) if payload.reference_id else None,
    })
    return ReserveResponse(reservations=reservations, total_quantity=total)


@router.post("/release")
def release_stock(
    payload: ReleaseRequest,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.release")),
):
    if not payload.reservation_id and not (payload.reference_type and payload.reference_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "reservation_id ou (reference_type + reference_id) requis")
    try:
        count = reservation_service.release(
            db, user.tenant_id,
            reservation_id=payload.reservation_id,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            reason=payload.reason,
            resolved_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    log_action(db, user, "stock.release", "stock_reservation", None,
               {"count": count, "reason": payload.reason})
    return {"released": count}


@router.post("/consume", response_model=ReservationOut)
def consume_reservation(
    payload: ConsumeRequest,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.release")),
):
    try:
        res = reservation_service.consume(
            db, user.tenant_id,
            reservation_id=payload.reservation_id,
            moved_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    log_action(db, user, "stock.consume", "stock_reservation", str(res.id),
               {"quantity": float(res.quantity)})
    return res


@router.get("/reservations", response_model=Page[ReservationOut])
def list_reservations(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
    status_filter: str | None = Query(None, alias="status"),
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
    expires_within_hours: int | None = Query(None, ge=0, le=720),
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(StockReservation)
    count_stmt = select(func.count()).select_from(StockReservation)

    if status_filter:
        stmt = stmt.where(StockReservation.status == status_filter)
        count_stmt = count_stmt.where(StockReservation.status == status_filter)
    if reference_type:
        stmt = stmt.where(StockReservation.reference_type == reference_type)
        count_stmt = count_stmt.where(StockReservation.reference_type == reference_type)
    if reference_id:
        stmt = stmt.where(StockReservation.reference_id == reference_id)
        count_stmt = count_stmt.where(StockReservation.reference_id == reference_id)
    if item_id:
        stmt = stmt.where(StockReservation.item_id == item_id)
        count_stmt = count_stmt.where(StockReservation.item_id == item_id)

    # Filtre : réservations actives qui expirent dans <= N heures
    if expires_within_hours is not None:
        from datetime import datetime, timedelta
        cutoff = datetime.now(UTC) + timedelta(hours=expires_within_hours)
        cond = (
            StockReservation.status == "active",
            StockReservation.expires_at.isnot(None),
            StockReservation.expires_at <= cutoff,
        )
        stmt = stmt.where(*cond)
        count_stmt = count_stmt.where(*cond)

    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(StockReservation.expires_at.asc().nullslast(),
                      StockReservation.reserved_at.desc())
        .offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[ReservationOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/reservations/expire")
def expire_reservations(
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.release")),
):
    """À appeler périodiquement (cron, worker). Idempotent."""
    count = reservation_service.expire_due(db, user.tenant_id)
    log_action(db, user, "stock.reservations.expire", "stock_reservation", None, {"count": count})
    return {"expired": count}


@router.get("/reservations/by-reference", response_model=ReferenceReservationsOut)
def reservations_by_reference(
    reference_type: str = Query(..., pattern="^(prescription|pos|transfer|manual)$"),
    reference_id: uuid.UUID = Query(...),
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Toutes les réservations d'une référence (tous statuts) + agrégat par item."""
    rows = db.scalars(
        select(StockReservation)
        .where(
            StockReservation.reference_type == reference_type,
            StockReservation.reference_id == reference_id,
        )
        .order_by(StockReservation.reserved_at.asc())
    ).all()

    total_active = sum(
        float(r.quantity) for r in rows if r.status == "active"
    )

    # Agrégat par (item_type, item_id) pour affichage compact
    agg: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r.item_type, str(r.item_id))
        entry = agg.setdefault(key, {
            "item_type": r.item_type,
            "item_id": str(r.item_id),
            "total_quantity_active": 0.0,
            "total_quantity_consumed": 0.0,
            "total_quantity_released": 0.0,
            "total_quantity_expired": 0.0,
            "reservations_count": 0,
        })
        entry["reservations_count"] += 1
        if r.status == "active":
            entry["total_quantity_active"] += float(r.quantity)
        elif r.status == "consumed":
            entry["total_quantity_consumed"] += float(r.quantity)
        elif r.status == "released":
            entry["total_quantity_released"] += float(r.quantity)
        elif r.status == "expired":
            entry["total_quantity_expired"] += float(r.quantity)

    return ReferenceReservationsOut(
        reference_type=reference_type,
        reference_id=reference_id,
        total_active_quantity=total_active,
        total_reservations=len(rows),
        reservations=rows,
        by_item=list(agg.values()),
    )


@router.post("/reservations/reference/consume", response_model=ConsumeByReferenceOut)
def consume_by_reference(
    payload: ConsumeByReferenceRequest,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("stock.release")),
):
    """Consomme toutes les réservations actives d'une référence en un appel."""
    try:
        count, total, ids = reservation_service.consume_by_reference(
            db, user.tenant_id,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            moved_by=payload.moved_by or user.id,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    log_action(db, user, "stock.consume_by_reference", "stock_reservation", None, {
        "reference_type": payload.reference_type,
        "reference_id": str(payload.reference_id),
        "consumed": count,
        "total_quantity": total,
    })
    return ConsumeByReferenceOut(consumed=count, total_quantity=total, reservation_ids=ids)
