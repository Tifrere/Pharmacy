import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.patient import Patient
from app.models.prescription import Prescription, PrescriptionLine
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.prescription import PrescriptionCreate, PrescriptionOut

router = APIRouter(prefix="/prescriptions", tags=["prescriptions"])


@router.get("", response_model=Page[PrescriptionOut])
def list_prescriptions(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("prescriptions.read")),
    status_filter: str | None = Query(None, alias="status"),
    patient_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(Prescription).where(Prescription.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Prescription).where(Prescription.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(Prescription.status == status_filter)
        count_stmt = count_stmt.where(Prescription.status == status_filter)
    if patient_id:
        stmt = stmt.where(Prescription.patient_id == patient_id)
        count_stmt = count_stmt.where(Prescription.patient_id == patient_id)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(Prescription.issued_date.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PrescriptionOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=PrescriptionOut, status_code=201)
def create_prescription(
    payload: PrescriptionCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("prescriptions.write")),
):
    patient = db.get(Patient, payload.patient_id)
    if not patient or patient.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient introuvable")

    presc = Prescription(
        patient_id=payload.patient_id,
        prescriber_name=payload.prescriber_name,
        prescriber_id=payload.prescriber_id,
        issued_date=payload.issued_date, source=payload.source,
        document_url=payload.document_url, notes=payload.notes,
        status="received",
    )
    db.add(presc); db.flush()
    for line in payload.lines:
        db.add(PrescriptionLine(prescription_id=presc.id, **line.model_dump()))
    db.flush()
    log_action(db, user, "prescriptions.create", "prescription", str(presc.id),
               {"lines": len(payload.lines)})
    return presc


@router.get("/{prescription_id}", response_model=PrescriptionOut)
def get_prescription(
    prescription_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("prescriptions.read")),
):
    p = db.get(Prescription, prescription_id)
    if not p or p.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ordonnance introuvable")
    return p


@router.post("/{prescription_id}/validate", response_model=PrescriptionOut)
def validate_prescription(
    prescription_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("prescriptions.validate")),
):
    p = db.get(Prescription, prescription_id)
    if not p or p.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ordonnance introuvable")
    if p.status != "received":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {p.status} incompatible")
    p.status = "validated"
    p.validated_by = user.id
    p.validated_at = datetime.utcnow()
    log_action(db, user, "prescriptions.validate", "prescription", str(p.id), {})
    return p


@router.post("/{prescription_id}/reject", response_model=PrescriptionOut)
def reject_prescription(
    prescription_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("prescriptions.validate")),
):
    p = db.get(Prescription, prescription_id)
    if not p or p.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ordonnance introuvable")
    if p.status != "received":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {p.status} incompatible")
    p.status = "rejected"
    log_action(db, user, "prescriptions.reject", "prescription", str(p.id), {})
    return p
