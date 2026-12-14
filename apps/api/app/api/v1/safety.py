import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.safety import Allergy, DrugInteraction
from app.models.user import User
from app.schemas.safety import (
    AllergyCreate,
    AllergyOut,
    InteractionCreate,
    InteractionOut,
)

router = APIRouter(prefix="/safety", tags=["safety"])


@router.post("/allergies", response_model=AllergyOut, status_code=201)
def create_allergy(
    payload: AllergyCreate, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("safety.write")),
):
    a = Allergy(**payload.model_dump())
    db.add(a); db.flush()
    return a


@router.get("/allergies", response_model=list[AllergyOut])
def list_allergies(
    patient_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("safety.read")),
):
    return db.scalars(select(Allergy).where(Allergy.patient_id == patient_id)).all()


@router.post("/interactions", response_model=InteractionOut, status_code=201)
def create_interaction(
    payload: InteractionCreate, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("safety.write")),
):
    i = DrugInteraction(**payload.model_dump())
    db.add(i); db.flush()
    return i


@router.get("/interactions", response_model=list[InteractionOut])
def list_interactions(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("safety.read")),
):
    return db.scalars(select(DrugInteraction)).all()
