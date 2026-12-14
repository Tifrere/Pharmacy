import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.patient import Patient
from app.models.user import User
from app.schemas.pagination import Page, SortDir
from app.schemas.patient import PatientCreate, PatientOut, PatientUpdate
from app.services.search import or_search

router = APIRouter(prefix="/patients", tags=["patients"])

SORTABLE = {
    "last_name": Patient.last_name,
    "first_name": Patient.first_name,
    "dob": Patient.dob,
    "created_at": Patient.created_at,
}


@router.get("", response_model=Page[PatientOut])
def list_patients(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("patients.read")),
    q: str | None = None,
    sort: str = Query("last_name", pattern="^(last_name|first_name|dob|created_at)$"),
    dir: SortDir = SortDir.asc,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_deleted: bool = False,
):
    base = select(Patient)
    count_stmt = select(func.count()).select_from(Patient)

    if not include_deleted:
        base = base.where(Patient.deleted_at.is_(None))
        count_stmt = count_stmt.where(Patient.deleted_at.is_(None))

    if q:
        cond = or_search(q, Patient.first_name, Patient.last_name, Patient.phone, Patient.email)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)

    total = db.scalar(count_stmt) or 0
    col = SORTABLE[sort]
    order = col.asc() if dir == SortDir.asc else col.desc()

    items = db.scalars(base.order_by(order, Patient.id).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PatientOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=PatientOut, status_code=201)
def create_patient(
    payload: PatientCreate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("patients.write")),
):
    obj = Patient(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "patients.create", "patient", str(obj.id), payload.model_dump())
    return obj


@router.get("/{patient_id}", response_model=PatientOut)
def get_patient(
    patient_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("patients.read")),
):
    obj = db.get(Patient, patient_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient introuvable")
    return obj


@router.patch("/{patient_id}", response_model=PatientOut)
def update_patient(
    patient_id: uuid.UUID,
    payload: PatientUpdate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("patients.write")),
):
    obj = db.get(Patient, patient_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient introuvable")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "patients.update", "patient", str(obj.id), changes)
    return obj


@router.delete("/{patient_id}", status_code=204)
def delete_patient(
    patient_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("patients.write")),
):
    obj = db.get(Patient, patient_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "patients.delete", "patient", str(obj.id), {})
    return None
