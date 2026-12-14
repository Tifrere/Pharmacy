import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.pharmacovigilance import AdverseEvent
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.pharmacovigilance import AdverseEventCreate, AdverseEventOut

router = APIRouter(prefix="/pharmacovigilance", tags=["pharmacovigilance"])


@router.get("/events", response_model=Page[AdverseEventOut])
def list_events(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pharmacovigilance.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(AdverseEvent)
    count_stmt = select(func.count()).select_from(AdverseEvent)
    if status_filter:
        stmt = stmt.where(AdverseEvent.status == status_filter)
        count_stmt = count_stmt.where(AdverseEvent.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(AdverseEvent.reported_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[AdverseEventOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/events", response_model=AdverseEventOut, status_code=201)
def create_event(
    payload: AdverseEventCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pharmacovigilance.write")),
):
    e = AdverseEvent(**payload.model_dump(), reported_by=user.id)
    db.add(e); db.flush()
    log_action(db, user, "pharmacovigilance.create", "adverse_event", str(e.id),
               {"severity": payload.severity})
    return e


@router.patch("/events/{event_id}", response_model=AdverseEventOut)
def update_event_status(
    event_id: uuid.UUID, payload: dict, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pharmacovigilance.write")),
):
    e = db.get(AdverseEvent, event_id)
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Événement introuvable")
    if "status" in payload:
        e.status = payload["status"]
    if "regulatory_ref" in payload:
        e.regulatory_ref = payload["regulatory_ref"]
    log_action(db, user, "pharmacovigilance.update", "adverse_event", str(e.id), payload)
    return e
