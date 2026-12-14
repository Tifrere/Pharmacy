import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.batch import Batch
from app.models.medication import Medication
from app.models.product import Product
from app.models.stock import StockItem
from app.models.user import User
from app.models.warehouse import Warehouse
from app.schemas.reports import (
    ExpiringLine,
    ExpiringReport,
    StockoutLine,
    StockoutReport,
)
from app.schemas.reports_summary import ReportsSummary, SummaryKPI
from app.services.export import to_csv
from app.services.pdf import expiring_pdf, stockouts_pdf
from app.services.pdf_summary import summary_pdf

router = APIRouter(prefix="/reports", tags=["reports"])


def _item_meta(db: Session, item_type: str, item_id) -> tuple[str | None, str | None]:
    if item_type == "medication":
        m = db.get(Medication, item_id)
        return (m.code, m.name) if m else (None, None)
    p = db.get(Product, item_id)
    return (p.sku, p.name) if p else (None, None)


@router.get("/stockouts", response_model=StockoutReport)
def stockout_report(
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Lignes dont la quantité <= reorder_level.

    Agrégation : par (item_type, item_id, warehouse_id). Le reorder_level
    retenu est le max des reorder_level de la warehouse (le plus contraignant).
    """
    stmt = select(StockItem).where(StockItem.reorder_level.isnot(None))
    if warehouse_id:
        stmt = stmt.where(StockItem.warehouse_id == warehouse_id)
    rows = db.scalars(stmt).all()

    # Agrégat (item, warehouse) -> qty total, reorder_level max
    agg: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        key = (r.item_type, str(r.item_id), str(r.warehouse_id))
        entry = agg.setdefault(key, {
            "quantity": 0.0,
            "reorder_level": 0.0,
        })
        entry["quantity"] += float(r.quantity)
        entry["reorder_level"] = max(entry["reorder_level"], float(r.reorder_level))

    lines: list[StockoutLine] = []
    for (item_type, item_id, wh_id), entry in agg.items():
        if entry["quantity"] > entry["reorder_level"]:
            continue
        code, name = _item_meta(db, item_type, uuid.UUID(item_id))
        wh = db.get(Warehouse, uuid.UUID(wh_id))
        shortfall = entry["reorder_level"] - entry["quantity"]
        # Suggestion : couvrir le seuil + 50 % de marge, arrondi à l'unité supérieure
        suggested = max(1.0, round(shortfall * 1.5 + 0.499))
        lines.append(StockoutLine(
            item_type=item_type, item_id=item_id, code=code, name=name,
            warehouse_id=wh_id, warehouse_name=wh.name if wh else None,
            quantity=entry["quantity"], reorder_level=entry["reorder_level"],
            shortfall=round(shortfall, 3), suggested_order_qty=suggested,
        ))

    lines.sort(key=lambda l: (-l.shortfall, l.name or ""))
    return StockoutReport(
        generated_at=datetime.utcnow().isoformat(),
        warehouse_id=str(warehouse_id) if warehouse_id else None,
        total_lines=len(lines), lines=lines,
    )


def _bucket(days: int) -> str:
    if days < 0:
        return "expired"
    if days <= 7:
        return "j0_j7"
    if days <= 30:
        return "j8_j30"
    return "j31_j90"


@router.get("/expiring", response_model=ExpiringReport)
def expiring_report(
    horizon_days: int = Query(90, ge=0, le=365),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    """Lots actifs dont la péremption est <= aujourd'hui + horizon_days
    (inclut les lots déjà expirés). Quantité restante = somme stock_items
    pour ce lot (filtrée par entrepôt si fourni)."""
    today = date.today()
    cutoff = today + timedelta(days=horizon_days)

    batch_stmt = select(Batch).where(
        Batch.deleted_at.is_(None),
        Batch.expiry_date <= cutoff,
        Batch.status != "recalled",
    )
    batches = db.scalars(batch_stmt).all()

    lines: list[ExpiringLine] = []
    total_qty = 0.0
    total_value = 0.0

    for b in batches:
        stmt = select(func.coalesce(func.sum(StockItem.quantity), 0)).where(
            StockItem.batch_id == b.id,
        )
        if warehouse_id:
            stmt = stmt.where(StockItem.warehouse_id == warehouse_id)
        qty = float(db.scalar(stmt) or 0)
        if qty <= 0:
            continue

        code, name = _item_meta(db, b.item_type, b.item_id)
        days = (b.expiry_date - today).days
        value = float(b.unit_cost or 0) * qty
        total_qty += qty
        total_value += value

        lines.append(ExpiringLine(
            batch_id=str(b.id), lot_number=b.lot_number,
            item_type=b.item_type, item_id=str(b.item_id),
            code=code, name=name,
            expiry_date=b.expiry_date.isoformat(),
            days_to_expiry=days, quantity_remaining=qty,
            bucket=_bucket(days), value_at_cost=round(value, 2),
        ))

    # Tri : expirés d'abord, puis par date
    lines.sort(key=lambda l: (l.days_to_expiry, l.lot_number))
    return ExpiringReport(
        generated_at=datetime.utcnow().isoformat(),
        horizon_days=horizon_days,
        total_lines=len(lines),
        total_quantity=round(total_qty, 3),
        total_value=round(total_value, 2),
        lines=lines,
    )


@router.get("/stockouts.pdf")
def stockout_report_pdf(
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    report = stockout_report(warehouse_id=warehouse_id, db=db, _=_)
    content = stockouts_pdf(report)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="stockouts.pdf"'},
    )


@router.get("/expiring.pdf")
def expiring_report_pdf(
    horizon_days: int = Query(90, ge=0, le=365),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    report = expiring_report(horizon_days=horizon_days, warehouse_id=warehouse_id, db=db, _=_)
    content = expiring_pdf(report)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="expiring-{horizon_days}d.pdf"'},
    )


def _build_summary(
    db: Session, horizon_days: int, warehouse_id,
) -> ReportsSummary:
    """Construit l'objet ReportsSummary à partir des deux rapports + KPI."""
    stockouts_report = stockout_report(warehouse_id=warehouse_id, db=db, _=None)
    expiring_report_obj = expiring_report(
        horizon_days=horizon_days, warehouse_id=warehouse_id, db=db, _=None,
    )

    # KPI stock value & active products
    stock_value = float(db.scalar(
        select(func.coalesce(
            func.sum(StockItem.quantity * func.coalesce(Batch.unit_cost, 0)), 0
        ))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(Batch.deleted_at.is_(None))
    ) or 0)

    active_meds = db.scalar(select(func.count()).select_from(Medication).where(
        Medication.deleted_at.is_(None), Medication.is_active == True  # noqa: E712
    )) or 0
    active_prods = db.scalar(select(func.count()).select_from(Product).where(
        Product.deleted_at.is_(None), Product.is_active == True  # noqa: E712
    )) or 0

    today = date.today()
    expiring_soon = db.scalar(
        select(func.count(Batch.id))
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(
            Batch.deleted_at.is_(None),
            Batch.status == "active",
            Batch.expiry_date <= today + timedelta(days=horizon_days),
            Batch.expiry_date >= today,
            StockItem.quantity > 0,
        )
    ) or 0
    expired = db.scalar(
        select(func.count(Batch.id))
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(
            Batch.deleted_at.is_(None),
            Batch.expiry_date < today,
            StockItem.quantity > 0,
        )
    ) or 0

    shortfall_total = sum(l.shortfall for l in stockouts_report.lines)

    kpi = SummaryKPI(
        stock_value=round(stock_value, 2),
        active_products=active_meds + active_prods,
        stockouts_count=stockouts_report.total_lines,
        expiring_soon_count=int(expiring_soon),
        expired_count=int(expired),
        expiring_value_at_cost=expiring_report_obj.total_value,
        stockout_shortfall_total=round(shortfall_total, 3),
    )
    return ReportsSummary(
        generated_at=datetime.utcnow().isoformat(),
        horizon_days=horizon_days,
        kpi=kpi,
        stockouts=[l.model_dump() for l in stockouts_report.lines],
        expiring=[l.model_dump() for l in expiring_report_obj.lines],
    )


@router.get("/summary.pdf")
def summary_report_pdf(
    horizon_days: int = Query(90, ge=0, le=365),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    summary = _build_summary(db, horizon_days, warehouse_id)
    content = summary_pdf(summary)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="summary-{horizon_days}d.pdf"'
        },
    )


@router.get("/stockouts.csv")
def stockout_report_csv(
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    report = stockout_report(warehouse_id=warehouse_id, db=db, _=None)
    cols = ["code", "name", "warehouse_name", "quantity", "reorder_level",
            "shortfall", "suggested_order_qty"]
    rows = [l.model_dump() for l in report.lines]
    content = to_csv(rows, cols)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="stockouts.csv"'},
    )


@router.get("/expiring.csv")
def expiring_report_csv(
    horizon_days: int = Query(90, ge=0, le=365),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("stock.read")),
):
    report = expiring_report(horizon_days=horizon_days,
                             warehouse_id=warehouse_id, db=db, _=None)
    cols = ["lot_number", "code", "name", "expiry_date", "days_to_expiry",
            "quantity_remaining", "value_at_cost", "bucket"]
    rows = [l.model_dump() for l in report.lines]
    content = to_csv(rows, cols)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="expiring-{horizon_days}d.csv"'
        },
    )
