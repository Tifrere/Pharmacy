import csv
import io
from typing import Any

from openpyxl import load_workbook
from sqlalchemy.orm import Session

IMPORT_SPECS: dict[str, dict[str, Any]] = {
    "medications": {
        "field_map": {
            "code": "code", "name": "name", "dci": "dci", "form": "form",
            "strength": "strength", "atc_code": "atc_code", "barcode": "barcode",
            "is_controlled": "is_controlled", "requires_prescription": "requires_prescription",
            "default_tax_rate": "default_tax_rate", "is_active": "is_active",
        },
        "bool_fields": {"is_controlled", "requires_prescription", "is_active"},
        "numeric_fields": {"default_tax_rate"},
        "required": {"code", "name"},
    },
    "products": {
        "field_map": {
            "sku": "sku", "name": "name", "category": "category", "brand": "brand",
            "barcode": "barcode", "default_tax_rate": "default_tax_rate", "is_active": "is_active",
        },
        "bool_fields": {"is_active"},
        "numeric_fields": {"default_tax_rate"},
        "required": {"sku", "name"},
    },
    "patients": {
        "field_map": {
            "first_name": "first_name", "last_name": "last_name", "dob": "dob",
            "gender": "gender", "phone": "phone", "email": "email",
            "address": "address", "insurance_id": "insurance_id", "external_id": "external_id",
        },
        "bool_fields": set(),
        "numeric_fields": set(),
        "required": {"first_name", "last_name"},
    },
    "customers": {
        "field_map": {
            "name": "name", "type": "type", "phone": "phone", "email": "email",
            "address": "address", "tax_id": "tax_id",
        },
        "bool_fields": set(),
        "numeric_fields": set(),
        "required": {"name"},
    },
    "suppliers": {
        "field_map": {
            "name": "name", "contact_name": "contact_name", "phone": "phone",
            "email": "email", "address": "address",
            "payment_terms_days": "payment_terms_days", "lead_time_days": "lead_time_days",
            "is_active": "is_active",
        },
        "bool_fields": {"is_active"},
        "numeric_fields": {"payment_terms_days", "lead_time_days"},
        "required": {"name"},
    },
}


def parse_csv(file_bytes: bytes) -> list[dict]:
    text = file_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    return [row for row in reader if any(v and str(v).strip() for v in row.values())]


def parse_xlsx(file_bytes: bytes) -> list[dict]:
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    out: list[dict] = []
    for row in rows[1:]:
        if all(v is None or str(v).strip() == "" for v in row):
            continue
        out.append({headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers))})
    return out


def parse_file(filename: str, file_bytes: bytes) -> list[dict]:
    name = (filename or "").lower()
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        return parse_xlsx(file_bytes)
    return parse_csv(file_bytes)


def _coerce(attr: str, raw: Any, bool_fields: set[str], numeric_fields: set[str]) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (int, float, bool)):
        if attr in bool_fields:
            return bool(raw)
        if attr in numeric_fields:
            return float(raw)
        return raw
    s = str(raw).strip()
    if s == "":
        return None
    if attr in bool_fields:
        return s.lower() in ("1", "true", "yes", "y", "oui")
    if attr in numeric_fields:
        return float(s)
    return s


def _validate_with_savepoint(db: Session, obj) -> None:
    """Flushe l'objet dans un savepoint pour déclencher les contraintes DB
    (CHECK, UNIQUE, NOT NULL) sans persister. Rollback du savepoint toujours."""
    nested = db.begin_nested()
    try:
        db.add(obj)
        db.flush()
    finally:
        nested.rollback()


def import_rows(
    db: Session,
    tenant_id,
    rows: list[dict],
    model_cls,
    spec: dict[str, Any],
    dry_run: bool = False,
) -> dict:
    field_map: dict[str, str] = spec["field_map"]
    bool_fields: set[str] = spec["bool_fields"]
    numeric_fields: set[str] = spec["numeric_fields"]
    required: set[str] = spec["required"]

    created = 0
    skipped = 0
    errors: list[dict] = []
    preview: list[dict] = []

    for idx, row in enumerate(rows, start=2):
        data: dict = {}
        try:
            for csv_col, attr in field_map.items():
                data[attr] = _coerce(attr, row.get(csv_col), bool_fields, numeric_fields)
            missing = [r for r in required if not data.get(r)]
            if missing:
                raise ValueError(f"Champs requis manquants: {', '.join(missing)}")

            data = {k: v for k, v in data.items() if v is not None}
            obj = model_cls(tenant_id=tenant_id, **data)

            if dry_run:
                _validate_with_savepoint(db, obj)
                preview.append({"line": idx, "data": data})
                created += 1
                continue

            # Savepoint par ligne : une ligne en erreur n'annule pas les lignes valides
            with db.begin_nested():
                db.add(obj)
                db.flush()
            created += 1
        except Exception as e:
            skipped += 1
            errors.append({"line": idx, "error": str(e)})

    if dry_run:
        db.rollback()
    else:
        db.commit()

    return {
        "dry_run": dry_run, "created": created, "skipped": skipped,
        "errors": errors[:100], "preview": preview[:20] if dry_run else [],
    }
