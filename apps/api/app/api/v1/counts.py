from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.customer import Customer
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User

router = APIRouter(prefix="/counts", tags=["counts"])


@router.get("")
def counts(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("dashboard.read")),
):
    def _c(model):
        return db.scalar(
            select(func.count()).select_from(model).where(model.deleted_at.is_(None))
        ) or 0

    return {
        "medications": _c(Medication),
        "products": _c(Product),
        "patients": _c(Patient),
        "customers": _c(Customer),
        "suppliers": _c(Supplier),
    }
