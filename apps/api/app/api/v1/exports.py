from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.customer import Customer
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.services.export import EXPORT_COLUMNS, to_csv, to_xlsx

router = APIRouter(prefix="/exports", tags=["exports"])

MODELS = {
    "medications": Medication, "products": Product, "patients": Patient,
    "customers": Customer, "suppliers": Supplier,
}


def _serialize(obj, cols):
    out = {}
    for c in cols:
        v = getattr(obj, c, None)
        if v is None:
            out[c] = ""
        elif isinstance(v, bool):
            out[c] = "true" if v else "false"
        elif hasattr(v, "isoformat"):
            out[c] = v.isoformat()
        else:
            out[c] = v
    return out


@router.get("/{entity}")
def export_entity(
    entity: str,
    fmt: str = Query("csv", pattern="^(csv|xlsx)$"),
    include_deleted: bool = False,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("exports.run")),
):
    if entity not in MODELS:
        raise HTTPException(404, f"Entité inconnue: {entity}")

    cols = EXPORT_COLUMNS[entity]
    stmt = select(MODELS[entity])
    if not include_deleted:
        stmt = stmt.where(MODELS[entity].deleted_at.is_(None))
    objs = db.scalars(stmt).all()
    rows = [_serialize(o, cols) for o in objs]

    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    if fmt == "xlsx":
        content = to_xlsx(rows, cols, sheet_name=entity)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        content = to_csv(rows, cols)
        media = "text/csv; charset=utf-8"
        ext = "csv"

    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{entity}-{ts}.{ext}"'},
    )
