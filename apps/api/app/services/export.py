import csv
import io
import uuid
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any

from openpyxl import Workbook


def to_csv(rows: Iterable[dict], columns: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c) for c in columns})
    return buf.getvalue().encode("utf-8-sig")


def _xlsx_cell(v: Any) -> Any:
    """openpyxl refuse les UUID et les dates avec fuseau horaire."""
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, datetime) and v.tzinfo is not None:
        return v.replace(tzinfo=None)
    if isinstance(v, Decimal):
        return float(v)
    return v


def to_xlsx(rows: Iterable[dict], columns: list[str], sheet_name: str = "export") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]
    ws.append(columns)
    for r in rows:
        ws.append([_xlsx_cell(r.get(c)) for c in columns])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


EXPORT_COLUMNS: dict[str, list[str]] = {
    "medications": [
        "id", "code", "name", "dci", "form", "strength", "atc_code", "barcode",
        "is_controlled", "requires_prescription", "default_tax_rate", "is_active",
        "deleted_at", "created_at",
    ],
    "products": ["id", "sku", "name", "category", "brand", "barcode",
                 "default_tax_rate", "is_active", "deleted_at", "created_at"],
    "patients": ["id", "first_name", "last_name", "dob", "gender", "phone", "email",
                 "address", "insurance_id", "external_id", "deleted_at", "created_at"],
    "customers": ["id", "name", "type", "phone", "email", "address", "tax_id",
                  "deleted_at", "created_at"],
    "suppliers": ["id", "name", "contact_name", "phone", "email", "address",
                  "payment_terms_days", "lead_time_days", "is_active", "deleted_at", "created_at"],
}
