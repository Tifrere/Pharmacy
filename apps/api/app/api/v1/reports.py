import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.config import settings
from app.core.deps import get_current_user, require_permission, tenant_db
from app.core.permissions import permissions_for_roles
from app.models.batch import Batch
from app.models.medication import Medication
from app.models.product import Product
from app.models.report import ReportDelivery, ReportExecution, ReportSchedule
from app.models.stock import StockItem
from app.models.tenant import Tenant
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
from app.services.pricing_service import local_today
from app.services.reports import engine
from app.services.reports import scheduling as sched
from app.services.reports.catalog import BY_CODE, REPORTS

router = APIRouter(prefix="/reports", tags=["reports"])


# ================================================================ moteur de rapports

class RunIn(BaseModel):
    format: str = Field("pdf", pattern="^(pdf|xlsx|csv|json)$")
    params: dict = Field(default_factory=dict)


class PreviewIn(BaseModel):
    params: dict = Field(default_factory=dict)


def _definition(code: str, user: User) -> engine.ReportDefinition:
    defn = BY_CODE.get(code)
    if not defn:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rapport inconnu")
    if defn.permission not in permissions_for_roles(user.roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Permission requise : {defn.permission}")
    return defn


def _execution_out(e: ReportExecution, users: dict | None = None) -> dict:
    return {
        "id": str(e.id), "report_code": e.report_code, "title": e.title, "params": e.params, "format": e.format,
        "status": e.status, "file_name": e.file_name, "size_bytes": e.size_bytes, "summary": e.summary,
        "duration_ms": e.duration_ms, "trigger": e.trigger, "created_at": e.created_at.isoformat() if e.created_at else None,
        "created_by": (users or {}).get(e.created_by),
    }


class ScheduleIn(BaseModel):
    report_code: str
    name: str | None = Field(None, max_length=200)
    format: str = Field("pdf", pattern="^(pdf|xlsx|csv|json)$")
    period: str | None = None
    params: dict = Field(default_factory=dict)
    frequency: str = Field(pattern="^(daily|weekly|monthly)$")
    hour: int = Field(ge=0, le=23)
    minute: int = Field(0, ge=0, le=59)
    weekday: int | None = Field(None, ge=0, le=6)
    day_of_month: int | None = Field(None, ge=1, le=28)
    emails: list[str] = Field(default_factory=list)
    whatsapp_numbers: list[str] = Field(default_factory=list)
    is_active: bool = True


class SchedulePatch(BaseModel):
    is_active: bool | None = None


def _schedule_out(s: ReportSchedule, users: dict | None = None) -> dict:
    defn = BY_CODE.get(s.report_code)
    return {
        "id": str(s.id), "report_code": s.report_code, "report_title": defn.title if defn else s.report_code,
        "name": s.name, "format": s.format, "period": s.period,
        "period_label": sched.PERIODS.get(s.period or "", None), "params": s.params, "frequency": s.frequency,
        "hour": s.hour, "minute": s.minute, "weekday": s.weekday, "day_of_month": s.day_of_month,
        "when": sched.describe(s), "emails": s.emails, "whatsapp_numbers": s.whatsapp_numbers,
        "is_active": s.is_active, "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None, "last_status": s.last_status,
        "last_error": s.last_error, "last_execution_id": str(s.last_execution_id) if s.last_execution_id else None,
        "created_by": (users or {}).get(s.created_by),
    }


def _delivery_out(d: ReportDelivery) -> dict:
    return {"id": str(d.id), "execution_id": str(d.execution_id), "schedule_id": str(d.schedule_id) if d.schedule_id
            else None, "channel": d.channel, "recipient": d.recipient, "status": d.status, "error": d.error,
            "created_at": d.created_at.isoformat() if d.created_at else None}


def _check_schedule_rights(user: User, code: str) -> engine.ReportDefinition:
    if "reports.schedule" not in permissions_for_roles(user.roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission requise : reports.schedule")
    defn = _definition(code, user)
    if not defn.available:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ce rapport n'est pas encore disponible")
    return defn


@router.get("/scheduling/options")
def scheduling_options(user: User = Depends(get_current_user)):
    """Périodes, fréquences et état des canaux d'envoi (réels ou simulés)."""
    return {
        "periods": sched.PERIODS, "frequencies": sched.FREQUENCIES, "weekdays": sched.WEEKDAYS,
        "timezone": settings.PHARMACY_TIMEZONE,
        "email_mode": "smtp" if settings.SMTP_HOST else "demo",
        "scheduler_enabled": settings.SCHEDULER_ENABLED,
        "can_schedule": "reports.schedule" in permissions_for_roles(user.roles),
    }


@router.get("/schedules")
def list_schedules(db: Session = Depends(tenant_db), user: User = Depends(get_current_user)):
    perms = permissions_for_roles(user.roles)
    allowed = [r.code for r in REPORTS if r.permission in perms]
    rows = db.scalars(select(ReportSchedule).where(ReportSchedule.report_code.in_(allowed))
                      .order_by(ReportSchedule.next_run_at.asc().nulls_last())).all()
    users = dict(db.execute(select(User.id, User.full_name)).all())
    return [_schedule_out(s, users) for s in rows]


@router.post("/schedules", status_code=201)
def create_schedule(payload: ScheduleIn, db: Session = Depends(tenant_db), user: User = Depends(get_current_user)):
    defn = _check_schedule_rights(user, payload.report_code)
    try:
        if not engine.schedulable(defn):
            raise sched.ScheduleError("Ce rapport porte sur un lot ou un patient précis : il se lance à la demande")
        if payload.format not in defn.formats:
            raise sched.ScheduleError(f"Format {payload.format} non proposé pour ce rapport")
        if sched.needs_period(defn) and payload.period not in sched.PERIODS:
            raise sched.ScheduleError("Choisissez la période couverte par le rapport")
        sched.validate_timing(payload.frequency, payload.hour, payload.minute, payload.weekday, payload.day_of_month)
        emails, numbers = sched.normalize_recipients(payload.emails, payload.whatsapp_numbers)
        fixed = {k: v for k, v in payload.params.items()
                 if k in {p.name for p in defn.params if p.kind in ("warehouse", "int")}}
        engine.parse_params(defn, sched.resolve_params(defn, payload.period, fixed, local_today()))      # vérifie les paramètres fixes
    except (sched.ScheduleError, engine.ReportError) as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))
    s = ReportSchedule(
        report_code=defn.code, name=(payload.name or defn.title).strip(), format=payload.format,
        period=payload.period if sched.needs_period(defn) else None, params=engine.params_to_json(
            {k: v for k, v in fixed.items() if v not in (None, "")}),
        frequency=payload.frequency, hour=payload.hour, minute=payload.minute,
        weekday=payload.weekday if payload.frequency == "weekly" else None,
        day_of_month=payload.day_of_month if payload.frequency == "monthly" else None,
        emails=emails, whatsapp_numbers=numbers, is_active=payload.is_active, created_by=user.id,
    )
    s.next_run_at = sched.next_run(s, datetime.now(UTC))
    db.add(s)
    db.flush()
    log_action(db, user, "report.schedule.create", "report_schedule", str(s.id),
               {"code": s.report_code, "when": sched.describe(s), "emails": emails, "whatsapp": numbers})
    return _schedule_out(s, {user.id: user.full_name})


def _get_schedule(db: Session, schedule_id, user: User) -> ReportSchedule:
    s = db.get(ReportSchedule, schedule_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Planification introuvable")
    _check_schedule_rights(user, s.report_code)
    return s


@router.patch("/schedules/{schedule_id}")
def update_schedule(schedule_id: uuid.UUID, payload: SchedulePatch, db: Session = Depends(tenant_db),
                    user: User = Depends(get_current_user)):
    s = _get_schedule(db, schedule_id, user)
    if payload.is_active is not None and payload.is_active != s.is_active:
        s.is_active = payload.is_active
        if s.is_active:
            s.next_run_at = sched.next_run(s, datetime.now(UTC))
        log_action(db, user, "report.schedule.activate" if s.is_active else "report.schedule.pause",
                   "report_schedule", str(s.id), {})
    db.flush()
    return _schedule_out(s)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: uuid.UUID, db: Session = Depends(tenant_db), user: User = Depends(get_current_user)):
    s = _get_schedule(db, schedule_id, user)
    log_action(db, user, "report.schedule.delete", "report_schedule", str(s.id), {"code": s.report_code})
    db.delete(s)


@router.post("/schedules/{schedule_id}/run-now")
def run_schedule_now(schedule_id: uuid.UUID, db: Session = Depends(tenant_db),
                     user: User = Depends(get_current_user)):
    """Exécute et envoie tout de suite, sans décaler l'échéance prévue."""
    s = _get_schedule(db, schedule_id, user)
    ex = sched.run_schedule(db, s, advance=False)
    log_action(db, user, "report.schedule.run_now", "report_schedule", str(s.id), {"status": s.last_status})
    deliveries = db.scalars(select(ReportDelivery).where(ReportDelivery.execution_id == ex.id)).all() if ex else []
    return {"schedule": _schedule_out(s), "deliveries": [_delivery_out(d) for d in deliveries]}


@router.get("/deliveries")
def list_deliveries(schedule_id: uuid.UUID | None = None, limit: int = Query(30, ge=1, le=200),
                    db: Session = Depends(tenant_db), user: User = Depends(get_current_user)):
    perms = permissions_for_roles(user.roles)
    allowed = [r.code for r in REPORTS if r.permission in perms]
    stmt = (select(ReportDelivery, ReportExecution.title)
            .join(ReportExecution, ReportExecution.id == ReportDelivery.execution_id)
            .where(ReportExecution.report_code.in_(allowed)))
    if schedule_id:
        stmt = stmt.where(ReportDelivery.schedule_id == schedule_id)
    rows = db.execute(stmt.order_by(ReportDelivery.created_at.desc()).limit(limit)).all()
    return [_delivery_out(d) | {"title": t} for d, t in rows]


@router.get("")
def report_catalog(user: User = Depends(get_current_user)):
    """Catalogue : tous les rapports, avec les droits de l'utilisateur et leur disponibilité."""
    perms = permissions_for_roles(user.roles)
    return {"categories": engine.CATEGORIES, "reports": [r.meta(perms) for r in REPORTS]}


@router.get("/executions")
def report_executions(
    code: str | None = None, limit: int = Query(30, ge=1, le=200),
    db: Session = Depends(tenant_db), user: User = Depends(get_current_user),
):
    """Historique des exécutions, limité aux rapports que l'utilisateur peut lire."""
    perms = permissions_for_roles(user.roles)
    allowed = [r.code for r in REPORTS if r.permission in perms]
    stmt = select(ReportExecution).where(ReportExecution.report_code.in_(allowed))
    if code:
        stmt = stmt.where(ReportExecution.report_code == code)
    rows = db.scalars(stmt.order_by(ReportExecution.created_at.desc()).limit(limit)).all()
    users = dict(db.execute(select(User.id, User.full_name)).all())
    return [_execution_out(e, users) for e in rows]


@router.get("/executions/{execution_id}/download")
def report_download(execution_id: uuid.UUID, db: Session = Depends(tenant_db),
                    user: User = Depends(get_current_user)):
    e = db.get(ReportExecution, execution_id)
    if not e or e.content is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fichier introuvable")
    _definition(e.report_code, user)
    log_action(db, user, "report.download", "report_execution", str(e.id), {"code": e.report_code})
    return Response(content=e.content, media_type=e.content_type or "application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{e.file_name}"'})


@router.post("/{code}/preview")
def report_preview(code: str, payload: PreviewIn, db: Session = Depends(tenant_db),
                   user: User = Depends(get_current_user)):
    """Calcule le rapport et renvoie sa structure (aperçu à l'écran, rien n'est archivé)."""
    defn = _definition(code, user)
    try:
        params = engine.parse_params(defn, payload.params)
        result = engine.build(db, defn, db.get(Tenant, user.tenant_id), params)
    except engine.ReportError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))
    return {"params": engine.params_to_json(params), "result": result.to_dict()}


@router.post("/{code}/run", status_code=201)
def report_run(code: str, payload: RunIn, db: Session = Depends(tenant_db),
               user: User = Depends(get_current_user)):
    """Exécute le rapport, produit le fichier demandé et l'archive dans l'historique."""
    defn = _definition(code, user)
    try:
        e = engine.run(db, defn, db.get(Tenant, user.tenant_id), user, payload.params, payload.format)
    except engine.ReportError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))
    log_action(db, user, "report.run", "report_execution", str(e.id),
               {"code": code, "format": payload.format, "params": e.params})
    return _execution_out(e, {user.id: user.full_name})


@router.get("/{code}/history")
def report_history(code: str, limit: int = Query(20, ge=1, le=200), db: Session = Depends(tenant_db),
                   user: User = Depends(get_current_user)):
    _definition(code, user)
    return report_executions(code=code, limit=limit, db=db, user=user)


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
