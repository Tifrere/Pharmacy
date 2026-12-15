import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.medication import Medication
from app.models.user import User
from app.schemas.medication import (
    MedicationCreate,
    MedicationListOut,
    MedicationOut,
    MedicationUpdate,
)
from app.schemas.pagination import Page, SortDir
from app.schemas.traceability import ItemSupplierGroup
from app.services import compliance_service, pricing_service, traceability_service
from app.services.search import or_search

router = APIRouter(prefix="/medications", tags=["medications"])

SORTABLE = {
    "code": Medication.code,
    "name": Medication.name,
    "dci": Medication.dci,
    "atc_code": Medication.atc_code,
    "created_at": Medication.created_at,
}


@router.get("", response_model=Page[MedicationListOut])
def list_medications(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("medications.read")),
    q: str | None = None,
    is_active: bool | None = None,
    is_controlled: bool | None = None,
    sort: str = Query("name", pattern="^(code|name|dci|atc_code|created_at)$"),
    dir: SortDir = SortDir.asc,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_deleted: bool = False,
    supplier_id: uuid.UUID | None = Query(None, description="Articles ayant au moins un lot de ce fournisseur"),
):
    base = select(Medication)
    count_stmt = select(func.count()).select_from(Medication)

    if not include_deleted:
        base = base.where(Medication.deleted_at.is_(None))
        count_stmt = count_stmt.where(Medication.deleted_at.is_(None))

    if q:
        cond = or_search(q, Medication.name, Medication.dci, Medication.code, Medication.atc_code)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)
    if is_active is not None:
        base = base.where(Medication.is_active == is_active)
        count_stmt = count_stmt.where(Medication.is_active == is_active)
    if is_controlled is not None:
        base = base.where(Medication.is_controlled == is_controlled)
        count_stmt = count_stmt.where(Medication.is_controlled == is_controlled)

    if supplier_id:
        cond = traceability_service.supplied_by("medication", Medication, supplier_id)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)

    total = db.scalar(count_stmt) or 0
    col = SORTABLE[sort]
    order = col.asc() if dir == SortDir.asc else col.desc()

    items = db.scalars(base.order_by(order, Medication.id).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    sup = traceability_service.suppliers_for_items(db, "medication", [i.id for i in items])
    prices = pricing_service.current_prices(db, "medication", [i.id for i in items])
    promos = pricing_service.current_promotions(db, "medication", [i.id for i in items])
    names = traceability_service.supplier_names(db, {i.default_supplier_id for i in items})
    out = [
        MedicationListOut.model_validate(i).model_copy(update={
            "suppliers": sup.get(i.id, []),
            "price": prices[i.id]["price"] if i.id in prices else None,
            "promo_price": (pricing_service.promo_price(prices[i.id]["price"], promos.get(i.id))
                            if i.id in prices else None),
            "default_supplier": (
                {"id": i.default_supplier_id, "name": names[i.default_supplier_id]}
                if i.default_supplier_id in names else None
            ),
        })
        for i in items
    ]
    return Page[MedicationListOut](items=out, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=MedicationOut, status_code=201)
def create_medication(
    payload: MedicationCreate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("medications.write")),
):
    traceability_service.check_supplier(db, payload.default_supplier_id)
    obj = Medication(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    # Conformité : une DCI de la liste réglementée rend le médicament réglementé d'office
    if not obj.is_controlled and compliance_service.match(obj, compliance_service.active_substances(db)):
        compliance_service.flag_medication(db, obj, user_id=user.id)
    log_action(db, user, "medications.create", "medication", str(obj.id), payload.model_dump())
    return obj


@router.get("/{medication_id}", response_model=MedicationOut)
def get_medication(
    medication_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("medications.read")),
):
    obj = db.get(Medication, medication_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Médicament introuvable")
    return obj


@router.patch("/{medication_id}", response_model=MedicationOut)
def update_medication(
    medication_id: uuid.UUID,
    payload: MedicationUpdate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("medications.write")),
):
    obj = db.get(Medication, medication_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Médicament introuvable")
    changes = payload.model_dump(exclude_unset=True)
    if "default_supplier_id" in changes:
        traceability_service.check_supplier(db, changes["default_supplier_id"])
    try:
        compliance_service.guard_unflag(db, obj, changes, user_id=user.id)
    except compliance_service.ComplianceError as e:
        db.commit()   # garder la trace du refus dans le journal
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    if not obj.is_controlled and compliance_service.match(obj, compliance_service.active_substances(db)):
        compliance_service.flag_medication(db, obj, user_id=user.id)
    log_action(db, user, "medications.update", "medication", str(obj.id), changes)
    return obj


@router.delete("/{medication_id}", status_code=204)
def delete_medication(
    medication_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("medications.write")),
):
    obj = db.get(Medication, medication_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Médicament introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "medications.delete", "medication", str(obj.id), {})
    return None


@router.get("/{medication_id}/suppliers", response_model=list[ItemSupplierGroup])
def medication_suppliers(
    medication_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("batches.read")),
):
    """Distributeurs de l'article et détail de ses lots par fournisseur (traçabilité)."""
    obj = db.get(Medication, medication_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    return traceability_service.supplier_breakdown(db, "medication", medication_id)
