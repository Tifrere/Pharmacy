from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.customer import Customer
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.services.csv_import import IMPORT_SPECS, import_rows, parse_file

router = APIRouter(prefix="/imports", tags=["imports"])

MODELS = {
    "medications": Medication, "products": Product, "patients": Patient,
    "customers": Customer, "suppliers": Supplier,
}


@router.post("/{entity}", status_code=200)
async def import_entity(
    entity: str,
    dry_run: bool = Query(False),
    file: UploadFile = File(...),
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("imports.run")),
):
    if entity not in MODELS:
        raise HTTPException(404, f"Entité inconnue: {entity}")
    content = await file.read()
    if not content:
        raise HTTPException(400, "Fichier vide")
    try:
        rows = parse_file(file.filename or "upload.csv", content)
    except Exception as e:
        raise HTTPException(400, f"Impossible de lire le fichier: {e}")

    tenant_id = db.execute(text("SELECT current_setting('app.tenant_id')::uuid")).scalar_one()
    result = import_rows(db, tenant_id, rows, MODELS[entity], IMPORT_SPECS[entity], dry_run=dry_run)
    if not dry_run:
        log_action(db, user, f"imports.{entity}", entity, None,
                   {"created": result["created"], "skipped": result["skipped"]})
    return result


@router.get("/templates/{entity}")
def download_template(entity: str):
    if entity not in IMPORT_SPECS:
        raise HTTPException(404, f"Entité inconnue: {entity}")
    headers = list(IMPORT_SPECS[entity]["field_map"].keys())
    return {"filename": f"{entity}_template.csv", "content": ",".join(headers) + "\n", "headers": headers}
