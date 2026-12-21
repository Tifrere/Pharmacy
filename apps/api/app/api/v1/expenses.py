"""Gestion des dépenses et des charges d'exploitation (module autonome)."""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.core.permissions import permissions_for_roles
from app.models.audit import AuditLog
from app.models.expense import (
    ExpenseAttachment,
    ExpenseBudget,
    ExpenseCategory,
    ExpensePayment,
    ExpenseRecurrence,
    Payee,
)
from app.models.finance import Expense
from app.models.user import User
from app.models.warehouse import Warehouse
from app.services import cash_service
from app.services import expense_service as xs
from app.services.pricing_service import local_today

router = APIRouter(prefix="/expenses", tags=["expenses"])

METHODS = "^(cash|bank|check|card|moncash|natcash|other)$"
SOURCES = "^(cash_register|bank|mobile_wallet|other)$"


def _err(e: Exception):
    code = status.HTTP_409_CONFLICT if isinstance(e, (xs.ExpenseError, cash_service.CashError)) else 400
    raise HTTPException(code, str(e))


# ---------------------------------------------------------------- schémas

class ExpenseIn(BaseModel):
    expense_date: date
    due_date: date | None = None
    category: str = Field(min_length=1, max_length=40)
    subcategory_id: uuid.UUID | None = None
    description: str = Field(min_length=2, max_length=255)
    payee_id: uuid.UUID | None = None
    amount: float = Field(gt=0, le=1_000_000_000)
    currency: str = Field("HTG", pattern="^[A-Z]{3}$")
    exchange_rate: float | None = Field(None, gt=0)
    nature: str | None = Field(None, pattern="^(fixed|variable)$")
    payment_method: str = Field("cash", pattern=METHODS)
    funding_source: str | None = Field(None, pattern=SOURCES)
    warehouse_id: uuid.UUID | None = None
    reference: str | None = Field(None, max_length=128)
    notes: str | None = Field(None, max_length=1000)
    submit: bool = True
    # Paiement immédiat (facultatif) : la dépense est réglée à la saisie
    pay_now: bool = False
    pay_source: str | None = Field(None, pattern=SOURCES)
    pay_cash_session_id: uuid.UUID | None = None


class ExpensePatch(BaseModel):
    expense_date: date | None = None
    due_date: date | None = None
    category: str | None = None
    subcategory_id: uuid.UUID | None = None
    description: str | None = Field(None, min_length=2, max_length=255)
    payee_id: uuid.UUID | None = None
    amount: float | None = Field(None, gt=0)
    currency: str | None = Field(None, pattern="^[A-Z]{3}$")
    exchange_rate: float | None = Field(None, gt=0)
    nature: str | None = Field(None, pattern="^(fixed|variable)$")
    payment_method: str | None = Field(None, pattern=METHODS)
    funding_source: str | None = Field(None, pattern=SOURCES)
    warehouse_id: uuid.UUID | None = None
    reference: str | None = Field(None, max_length=128)
    notes: str | None = Field(None, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class PaymentIn(BaseModel):
    paid_on: date | None = None
    amount: float = Field(gt=0)
    currency: str | None = Field(None, pattern="^[A-Z]{3}$")
    exchange_rate: float | None = Field(None, gt=0)
    method: str = Field(pattern=METHODS)
    source: str = Field(pattern=SOURCES)
    source_label: str | None = Field(None, max_length=120)
    cash_session_id: uuid.UUID | None = None
    reference: str | None = Field(None, max_length=128)


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    parent_id: uuid.UUID | None = None
    nature: str | None = Field(None, pattern="^(fixed|variable)$")
    sort_order: int | None = None


class CategoryPatch(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    nature: str | None = Field(None, pattern="^(fixed|variable)$")
    is_active: bool | None = None
    sort_order: int | None = None


class PayeeIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: str = Field("company", pattern="^(company|person|employee|administration|supplier)$")
    supplier_id: uuid.UUID | None = None
    phone: str | None = Field(None, max_length=40)
    email: str | None = Field(None, max_length=200)
    tax_id: str | None = Field(None, max_length=40)
    notes: str | None = Field(None, max_length=500)
    is_active: bool = True


class RecurrenceIn(BaseModel):
    description: str = Field(min_length=2, max_length=255)
    category: str
    subcategory_id: uuid.UUID | None = None
    payee_id: uuid.UUID | None = None
    warehouse_id: uuid.UUID | None = None
    amount: float = Field(gt=0)
    currency: str = Field("HTG", pattern="^(HTG|USD)$")
    nature: str = Field("fixed", pattern="^(fixed|variable)$")
    payment_method: str = Field("bank", pattern=METHODS)
    frequency: str = Field(pattern="^(weekly|monthly|quarterly|yearly)$")
    start_date: date
    end_date: date | None = None
    due_days: int = Field(0, ge=0, le=90)
    auto_validate: bool = True
    is_active: bool = True


class BudgetItem(BaseModel):
    category: str
    month: int = Field(ge=1, le=12)
    amount: float = Field(ge=0)


class BudgetIn(BaseModel):
    year: int = Field(ge=2020, le=2100)
    warehouse_id: uuid.UUID | None = None
    items: list[BudgetItem] = Field(max_length=12 * 200)


class BudgetCopyIn(BaseModel):
    from_year: int
    to_year: int
    change_pct: float = Field(0, ge=-90, le=500)
    warehouse_id: uuid.UUID | None = None


class SettingsIn(BaseModel):
    approval_threshold: float | None = Field(None, ge=0)
    self_approval: bool = True
    budget_alert_pct: int = Field(90, ge=50, le=100)
    receipt_required_above: float | None = Field(None, ge=0)


# ---------------------------------------------------------------- sortie

def _labels(db: Session) -> dict:
    cats = {c.id: c for c in db.scalars(select(ExpenseCategory))}
    return {"cats": cats, "codes": {c.code: c.name for c in cats.values() if c.parent_id is None},
            "payees": dict(db.execute(select(Payee.id, Payee.name)).all()),
            "sites": dict(db.execute(select(Warehouse.id, Warehouse.name)).all()),
            "users": dict(db.execute(select(User.id, User.full_name)).all())}


def _out(e: Expense, L: dict, n_att: int = 0) -> dict:
    sub = L["cats"].get(e.subcategory_id)
    return {
        "id": str(e.id), "number": e.number, "expense_date": e.expense_date.isoformat(),
        "due_date": e.due_date.isoformat() if e.due_date else None,
        "payment_date": e.payment_date.isoformat() if e.payment_date else None,
        "category": e.category, "category_label": L["codes"].get(e.category, e.category),
        "subcategory_id": str(e.subcategory_id) if e.subcategory_id else None,
        "subcategory_label": sub.name if sub else None,
        "description": e.description, "payee_id": str(e.payee_id) if e.payee_id else None,
        "payee": L["payees"].get(e.payee_id), "amount": float(e.amount),
        "amount_currency": float(e.amount_currency if e.amount_currency is not None else e.amount),
        "currency": e.currency, "exchange_rate": float(e.exchange_rate), "nature": e.nature,
        "status": e.status, "status_label": xs.STATUS_LABELS.get(e.status, e.status),
        "paid_amount": float(e.paid_amount), "remaining": round(float(e.amount) - float(e.paid_amount), 2),
        "payment_method": e.payment_method, "funding_source": e.funding_source,
        "warehouse_id": str(e.warehouse_id) if e.warehouse_id else None, "site": L["sites"].get(e.warehouse_id),
        "reference": e.reference, "notes": e.notes, "recurrence_id": str(e.recurrence_id) if e.recurrence_id else None,
        "created_by": L["users"].get(e.created_by), "approved_by": L["users"].get(e.approved_by),
        "approved_at": e.approved_at.isoformat() if e.approved_at else None,
        "rejection_reason": e.rejection_reason, "cancel_reason": e.cancel_reason,
        "overdue": bool(e.due_date and e.due_date < local_today() and e.status in ("validated", "partial")),
        "attachments": n_att, "created_at": e.created_at.isoformat() if e.created_at else None,
    }


def _get(db: Session, expense_id: uuid.UUID) -> Expense:
    e = db.get(Expense, expense_id)
    if not e or e.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dépense introuvable")
    return e


def _detail(db: Session, e: Expense) -> dict:
    L = _labels(db)
    pays = db.scalars(select(ExpensePayment).where(ExpensePayment.expense_id == e.id)
                      .order_by(ExpensePayment.paid_on, ExpensePayment.created_at)).all()
    atts = db.scalars(select(ExpenseAttachment).where(ExpenseAttachment.expense_id == e.id)
                      .order_by(ExpenseAttachment.created_at)).all()
    hist = db.scalars(select(AuditLog).where(AuditLog.entity == "expense", AuditLog.entity_id == str(e.id))
                      .order_by(AuditLog.created_at)).all()
    return {
        **_out(e, L, len(atts)),
        "payments": [{"id": str(p.id), "paid_on": p.paid_on.isoformat(), "amount": float(p.amount),
                      "amount_currency": float(p.amount_currency), "currency": p.currency,
                      "method": p.method, "method_label": xs.METHOD_LABELS.get(p.method, p.method),
                      "source": p.source, "source_label": p.source_label or xs.SOURCE_LABELS.get(p.source, p.source),
                      "reference": p.reference, "by": L["users"].get(p.created_by),
                      "from_cash": bool(p.cash_movement_id)} for p in pays],
        "attachment_list": [{"id": str(a.id), "filename": a.filename, "content_type": a.content_type, "size": a.size,
                             "uploaded_at": a.created_at.isoformat(), "by": L["users"].get(a.uploaded_by)}
                            for a in atts],
        "history": [{"at": h.created_at.isoformat(), "action": h.action, "by": L["users"].get(h.user_id),
                     "payload": h.payload} for h in hist],
    }


# ---------------------------------------------------------------- référentiel

@router.get("/meta")
def meta(db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read"))):
    from app.services.dashboard_service import current_rate
    st = xs.settings_for(db, user.tenant_id)
    perms = permissions_for_roles(list(user.roles or []))
    return {
        "categories": xs.categories(db, user.tenant_id),
        "payees": [{"id": str(p.id), "name": p.name, "kind": p.kind} for p in db.scalars(
            select(Payee).where(Payee.is_active.is_(True)).order_by(Payee.name))],
        "sites": [{"id": str(w.id), "name": w.name} for w in db.scalars(
            select(Warehouse).where(Warehouse.deleted_at.is_(None)).order_by(Warehouse.name))],
        "currencies": list(xs.CURRENCIES), "usd_rate": current_rate(db, user.tenant_id)["htg_per_usd"],
        "statuses": xs.STATUS_LABELS, "methods": xs.METHOD_LABELS, "sources": xs.SOURCE_LABELS,
        "frequencies": xs.FREQ_LABELS,
        "settings": {"approval_threshold": float(st.approval_threshold) if st.approval_threshold is not None else None,
                     "self_approval": st.self_approval, "budget_alert_pct": st.budget_alert_pct,
                     "receipt_required_above": float(st.receipt_required_above)
                     if st.receipt_required_above is not None else None},
        "can": {p.split(".")[1]: p in perms for p in
                ("expenses.write", "expenses.approve", "expenses.manage", "cash.write")},
    }


@router.get("/categories")
def list_categories(all: bool = False, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("expenses.read"))):
    return xs.categories(db, user.tenant_id, include_inactive=all)


@router.post("/categories", status_code=201)
def create_category(payload: CategoryIn, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("expenses.manage"))):
    try:
        c = xs.save_category(db, user.tenant_id, payload.model_dump())
    except xs.ExpenseError as e:
        _err(e)
    log_action(db, user, "expenses.category.create", "expense_category", str(c.id), payload.model_dump(mode="json"))
    return xs._cat(c)


@router.patch("/categories/{category_id}")
def update_category(category_id: uuid.UUID, payload: CategoryPatch, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("expenses.manage"))):
    try:
        c = xs.save_category(db, user.tenant_id, payload.model_dump(exclude_unset=True), category_id)
    except xs.ExpenseError as e:
        _err(e)
    log_action(db, user, "expenses.category.update", "expense_category", str(c.id),
               payload.model_dump(exclude_unset=True))
    return xs._cat(c)


@router.get("/payees")
def list_payees(db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read"))):
    rows = db.scalars(select(Payee).order_by(Payee.name)).all()
    stats = {pid: (float(a or 0), int(n), d) for pid, a, n, d in db.execute(
        select(Expense.payee_id, func.sum(Expense.amount), func.count(Expense.id), func.max(Expense.expense_date))
        .where(*xs.counted(Expense.payee_id.is_not(None))).group_by(Expense.payee_id))}
    return [{"id": str(p.id), "name": p.name, "kind": p.kind, "phone": p.phone, "email": p.email,
             "tax_id": p.tax_id, "notes": p.notes, "is_active": p.is_active,
             "supplier_id": str(p.supplier_id) if p.supplier_id else None,
             "total": stats.get(p.id, (0, 0, None))[0], "count": stats.get(p.id, (0, 0, None))[1],
             "last": stats[p.id][2].isoformat() if p.id in stats and stats[p.id][2] else None} for p in rows]


@router.post("/payees", status_code=201)
def create_payee(payload: PayeeIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("expenses.write"))):
    p = Payee(tenant_id=user.tenant_id, **payload.model_dump())
    db.add(p)
    db.flush()
    log_action(db, user, "expenses.payee.create", "payee", str(p.id), payload.model_dump(mode="json"))
    return {"id": str(p.id), "name": p.name, "kind": p.kind}


@router.patch("/payees/{payee_id}")
def update_payee(payee_id: uuid.UUID, payload: PayeeIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("expenses.write"))):
    p = db.get(Payee, payee_id)
    if not p:
        raise HTTPException(404, "Bénéficiaire introuvable")
    for k, v in payload.model_dump().items():
        setattr(p, k, v)
    log_action(db, user, "expenses.payee.update", "payee", str(p.id), payload.model_dump(mode="json"))
    return {"id": str(p.id), "name": p.name, "kind": p.kind}


# ---------------------------------------------------------------- analyses

def _month(year: int | None, month: int | None) -> tuple[int, int]:
    t = local_today()
    return year or t.year, month or t.month


@router.get("/dashboard")
def dashboard(year: int | None = None, month: int | None = Query(None, ge=1, le=12),
              warehouse_id: uuid.UUID | None = None, db: Session = Depends(tenant_db),
              user: User = Depends(require_permission("expenses.read"))):
    y, m = _month(year, month)
    xs.ensure_setup(db, user.tenant_id)
    return xs.dashboard(db, user.tenant_id, y, m, warehouse_id)


@router.get("/pnl")
def pnl(date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
        warehouse_id: uuid.UUID | None = None, db: Session = Depends(tenant_db),
        user: User = Depends(require_permission("finance.read"))):
    t = local_today()
    first, last = date_from or date(t.year, t.month, 1), date_to or t
    return xs.pnl(db, user.tenant_id, first, last, warehouse_id)


@router.get("/budget-vs-actual")
def budget_vs_actual(date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
                     warehouse_id: uuid.UUID | None = None, db: Session = Depends(tenant_db),
                     user: User = Depends(require_permission("expenses.read"))):
    t = local_today()
    return xs.budget_vs_actual(db, date_from or date(t.year, 1, 1), date_to or t, warehouse_id)


@router.get("/forecast")
def forecast(months: int = Query(3, ge=1, le=12), warehouse_id: uuid.UUID | None = None,
             db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read"))):
    return xs.forecast(db, user.tenant_id, months, warehouse_id=warehouse_id)


@router.get("/anomalies")
def anomalies(db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read"))):
    return xs.anomalies(db, user.tenant_id)


# ---------------------------------------------------------------- budgets

@router.get("/budgets")
def get_budgets(year: int, warehouse_id: uuid.UUID | None = None, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("expenses.read"))):
    q = select(ExpenseBudget).where(ExpenseBudget.year == year)
    q = q.where(ExpenseBudget.warehouse_id == warehouse_id) if warehouse_id else q.where(
        ExpenseBudget.warehouse_id.is_(None))
    items = [{"category": b.category, "month": b.month, "amount": float(b.amount)} for b in db.scalars(q)]
    actual = xs._monthly_totals(db, date(year, 1, 1), date(year, 12, 31), warehouse_id)
    return {"year": year, "items": items,
            "actual": [{"category": c, "month": m, "amount": round(a, 2)}
                       for (_y, m), v in actual.items() for c, a in v.items()]}


@router.put("/budgets")
def put_budgets(payload: BudgetIn, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("expenses.manage"))):
    q = select(ExpenseBudget).where(ExpenseBudget.year == payload.year)
    q = q.where(ExpenseBudget.warehouse_id == payload.warehouse_id) if payload.warehouse_id else q.where(
        ExpenseBudget.warehouse_id.is_(None))
    existing = {(b.category, b.month): b for b in db.scalars(q)}
    for it in payload.items:
        b = existing.get((it.category, it.month))
        if it.amount <= 0:
            if b:
                db.delete(b)
            continue
        if b:
            b.amount = it.amount
        else:
            db.add(ExpenseBudget(tenant_id=user.tenant_id, year=payload.year, month=it.month, category=it.category,
                                 warehouse_id=payload.warehouse_id, amount=it.amount))
    db.flush()
    log_action(db, user, "expenses.budget.save", "expense_budget", str(payload.year),
               {"year": payload.year, "warehouse_id": str(payload.warehouse_id) if payload.warehouse_id else None,
                "lines": len(payload.items), "total": round(sum(i.amount for i in payload.items), 2)})
    return {"ok": True}


@router.post("/budgets/copy")
def copy_budgets(payload: BudgetCopyIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("expenses.manage"))):
    """Reprend le budget (ou, à défaut, les dépenses réelles) d'une année sur une autre, avec une variation."""
    src = [b for b in db.scalars(select(ExpenseBudget).where(ExpenseBudget.year == payload.from_year))
           if b.warehouse_id == payload.warehouse_id]
    pairs = [(b.category, b.month, float(b.amount)) for b in src]
    if not pairs:
        actual = xs._monthly_totals(db, date(payload.from_year, 1, 1), date(payload.from_year, 12, 31),
                                    payload.warehouse_id)
        pairs = [(c, m, a) for (_y, m), v in actual.items() for c, a in v.items()]
    if not pairs:
        raise HTTPException(409, f"Ni budget ni dépense en {payload.from_year}")
    put_budgets(BudgetIn(year=payload.to_year, warehouse_id=payload.warehouse_id,
                         items=[BudgetItem(category=c, month=m, amount=round(a * (1 + payload.change_pct / 100), -2))
                                for c, m, a in pairs]), db, user)
    return {"ok": True, "lines": len(pairs), "source": "budget" if src else "réel"}


# ---------------------------------------------------------------- récurrences

def _rec_out(r: ExpenseRecurrence, L: dict, rate: float) -> dict:
    return {"id": str(r.id), "description": r.description, "category": r.category,
            "category_label": L["codes"].get(r.category, r.category),
            "subcategory_id": str(r.subcategory_id) if r.subcategory_id else None,
            "payee_id": str(r.payee_id) if r.payee_id else None, "payee": L["payees"].get(r.payee_id),
            "warehouse_id": str(r.warehouse_id) if r.warehouse_id else None, "site": L["sites"].get(r.warehouse_id),
            "amount": float(r.amount_currency), "currency": r.currency, "nature": r.nature,
            "payment_method": r.payment_method, "frequency": r.frequency,
            "frequency_label": xs.FREQ_LABELS[r.frequency], "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat() if r.end_date else None, "next_date": r.next_date.isoformat(),
            "due_days": r.due_days, "auto_validate": r.auto_validate, "is_active": r.is_active,
            "monthly_cost": round(xs.recurrence_monthly_cost(r, rate if r.currency == "USD" else 1), 2)}


@router.get("/recurrences")
def list_recurrences(db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read"))):
    rate = xs.rate_for(db, user.tenant_id, "USD")
    L = _labels(db)
    return [_rec_out(r, L, rate) for r in db.scalars(select(ExpenseRecurrence).order_by(
        ExpenseRecurrence.is_active.desc(), ExpenseRecurrence.next_date))]


def _rec_apply(r: ExpenseRecurrence, data: dict, db: Session):
    xs._check_category(db, data["category"], data.get("subcategory_id"))
    data = dict(data)
    data["amount_currency"] = data.pop("amount")
    for k, v in data.items():
        setattr(r, k, v)


@router.post("/recurrences", status_code=201)
def create_recurrence(payload: RecurrenceIn, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("expenses.manage"))):
    r = ExpenseRecurrence(tenant_id=user.tenant_id, created_by=user.id, next_date=payload.start_date)
    try:
        _rec_apply(r, payload.model_dump(), db)
    except xs.ExpenseError as e:
        _err(e)
    db.add(r)
    db.flush()
    n = xs.generate_due(db, user.tenant_id)
    log_action(db, user, "expenses.recurrence.create", "expense_recurrence", str(r.id),
               payload.model_dump(mode="json"))
    return {"id": str(r.id), "generated": n}


@router.patch("/recurrences/{rec_id}")
def update_recurrence(rec_id: uuid.UUID, payload: RecurrenceIn, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("expenses.manage"))):
    r = db.get(ExpenseRecurrence, rec_id)
    if not r:
        raise HTTPException(404, "Récurrence introuvable")
    start_changed = payload.start_date != r.start_date
    try:
        _rec_apply(r, payload.model_dump(), db)
    except xs.ExpenseError as e:
        _err(e)
    if start_changed and r.next_date < payload.start_date:
        r.next_date = payload.start_date
    db.flush()
    log_action(db, user, "expenses.recurrence.update", "expense_recurrence", str(r.id),
               payload.model_dump(mode="json"))
    return {"id": str(r.id)}


# ---------------------------------------------------------------- réglages

@router.put("/settings")
def put_settings(payload: SettingsIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("expenses.manage"))):
    st = xs.settings_for(db, user.tenant_id)
    for k, v in payload.model_dump().items():
        setattr(st, k, v)
    log_action(db, user, "expenses.settings.update", "expense_settings", str(user.tenant_id),
               payload.model_dump())
    return {"ok": True}


# ---------------------------------------------------------------- dépenses

@router.get("")
def list_expenses(
    status_: str | None = Query(None, alias="status"), category: str | None = None,
    payee_id: uuid.UUID | None = None, warehouse_id: uuid.UUID | None = None, nature: str | None = None,
    date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
    q: str | None = None, unpaid: bool = False, overdue: bool = False,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500),
    db: Session = Depends(tenant_db), user: User = Depends(require_permission("expenses.read")),
):
    xs.generate_due(db, user.tenant_id)
    f = [Expense.deleted_at.is_(None)]
    if status_:
        f.append(Expense.status.in_(status_.split(",")))
    if category:
        f.append(Expense.category == category)
    if payee_id:
        f.append(Expense.payee_id == payee_id)
    if warehouse_id:
        f.append(Expense.warehouse_id == warehouse_id)
    if nature:
        f.append(Expense.nature == nature)
    if date_from:
        f.append(Expense.expense_date >= date_from)
    if date_to:
        f.append(Expense.expense_date <= date_to)
    if q:
        f.append(xs.search_filter(q))
    if unpaid or overdue:
        f.append(Expense.status.in_(("validated", "partial")))
    if overdue:
        f.append(Expense.due_date < local_today())
    total, amount, paid = db.execute(select(func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0),
                                            func.coalesce(func.sum(Expense.paid_amount), 0)).where(*f)).one()
    order = [Expense.due_date, Expense.expense_date] if (unpaid or overdue) else [
        Expense.expense_date.desc(), Expense.created_at.desc()]
    rows = db.scalars(select(Expense).where(*f).order_by(*order).offset((page - 1) * size).limit(size)).all()
    n_att = dict(db.execute(select(ExpenseAttachment.expense_id, func.count(ExpenseAttachment.id))
                            .where(ExpenseAttachment.expense_id.in_([e.id for e in rows]))
                            .group_by(ExpenseAttachment.expense_id)).all()) if rows else {}
    L = _labels(db)
    return {"items": [_out(e, L, n_att.get(e.id, 0)) for e in rows], "total": int(total),
            "amount": round(float(amount), 2), "paid": round(float(paid), 2), "page": page, "size": size,
            "pages": (int(total) + size - 1) // size}


@router.post("", status_code=201)
def create_expense(payload: ExpenseIn, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("expenses.write"))):
    data = payload.model_dump()
    try:
        e = xs.create(db, user.tenant_id, user, data, submit=payload.submit)
        log_action(db, user, "expenses.create", "expense", str(e.id),
                   {"number": e.number, "amount": float(e.amount), "status": e.status})
        if payload.pay_now:
            if e.status != "validated":
                raise xs.ExpenseError("Dépense en attente de validation : le paiement se fera après validation")
            p = xs.pay(db, user.tenant_id, user, e, {
                "amount": float(e.amount_currency), "method": payload.payment_method,
                "source": payload.pay_source or ("cash_register" if payload.pay_cash_session_id else "other"),
                "cash_session_id": payload.pay_cash_session_id, "paid_on": payload.expense_date,
                "reference": payload.reference})
            log_action(db, user, "expenses.pay", "expense", str(e.id), {"amount": float(p.amount), "method": p.method})
    except (xs.ExpenseError, cash_service.CashError) as err:
        _err(err)
    return _detail(db, e)


@router.get("/attachments/{att_id}")
def download_attachment(att_id: uuid.UUID, db: Session = Depends(tenant_db),
                        user: User = Depends(require_permission("expenses.read"))):
    a = db.get(ExpenseAttachment, att_id)
    if not a:
        raise HTTPException(404, "Justificatif introuvable")
    return Response(a.data, media_type=a.content_type,
                    headers={"Content-Disposition": f'inline; filename="{a.filename}"'})


@router.delete("/attachments/{att_id}", status_code=204)
def delete_attachment(att_id: uuid.UUID, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("expenses.write"))):
    a = db.get(ExpenseAttachment, att_id)
    if not a:
        raise HTTPException(404, "Justificatif introuvable")
    log_action(db, user, "expenses.attachment.delete", "expense", str(a.expense_id), {"filename": a.filename})
    db.delete(a)


@router.get("/{expense_id}")
def get_expense(expense_id: uuid.UUID, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("expenses.read"))):
    return _detail(db, _get(db, expense_id))


@router.patch("/{expense_id}")
def update_expense(expense_id: uuid.UUID, payload: ExpensePatch, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("expenses.write"))):
    e = _get(db, expense_id)
    data = payload.model_dump(exclude_unset=True)
    try:
        if e.status in ("draft", "pending"):
            xs.update(db, user.tenant_id, user, e, data)
        else:
            extra = set(data) - {"due_date", "reference", "notes"}
            if extra:
                raise xs.ExpenseError("Dépense validée : seuls l'échéance, la référence et les notes se modifient")
            xs.update_after_validation(e, data)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.update", "expense", str(e.id), payload.model_dump(mode="json", exclude_unset=True))
    return _detail(db, e)


@router.post("/{expense_id}/submit")
def submit(expense_id: uuid.UUID, db: Session = Depends(tenant_db),
           user: User = Depends(require_permission("expenses.write"))):
    e = _get(db, expense_id)
    try:
        xs.submit_expense(db, user.tenant_id, user, e)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.submit", "expense", str(e.id), {"status": e.status})
    return _detail(db, e)


@router.post("/{expense_id}/approve")
def approve(expense_id: uuid.UUID, db: Session = Depends(tenant_db),
            user: User = Depends(require_permission("expenses.approve"))):
    e = _get(db, expense_id)
    try:
        xs.approve(db, user.tenant_id, user, e)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.approve", "expense", str(e.id), {"amount": float(e.amount)})
    return _detail(db, e)


@router.post("/{expense_id}/reject")
def reject(expense_id: uuid.UUID, payload: ReasonIn, db: Session = Depends(tenant_db),
           user: User = Depends(require_permission("expenses.approve"))):
    e = _get(db, expense_id)
    try:
        xs.reject(db, user, e, payload.reason)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.reject", "expense", str(e.id), {"reason": payload.reason})
    return _detail(db, e)


@router.post("/{expense_id}/cancel")
def cancel(expense_id: uuid.UUID, payload: ReasonIn, db: Session = Depends(tenant_db),
           user: User = Depends(require_permission("expenses.write"))):
    e = _get(db, expense_id)
    if e.status in ("validated", "partial", "paid") and "expenses.approve" not in permissions_for_roles(
            list(user.roles or [])):
        raise HTTPException(403, "Annuler une dépense validée demande le droit de validation")
    try:
        xs.cancel(db, e, payload.reason)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.cancel", "expense", str(e.id), {"reason": payload.reason})
    return _detail(db, e)


@router.post("/{expense_id}/payments", status_code=201)
def add_payment(expense_id: uuid.UUID, payload: PaymentIn, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("expenses.write"))):
    e = _get(db, expense_id)
    if payload.source == "cash_register" and "cash.write" not in permissions_for_roles(list(user.roles or [])):
        raise HTTPException(403, "Sortir des espèces d'une caisse demande le droit caisse")
    try:
        p = xs.pay(db, user.tenant_id, user, e, payload.model_dump())
    except (xs.ExpenseError, cash_service.CashError) as err:
        _err(err)
    log_action(db, user, "expenses.pay", "expense", str(e.id),
               {"amount": float(p.amount), "method": p.method, "source": p.source, "status": e.status})
    return _detail(db, e)


@router.delete("/{expense_id}/payments/{payment_id}")
def remove_payment(expense_id: uuid.UUID, payment_id: uuid.UUID, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("expenses.approve"))):
    e = _get(db, expense_id)
    try:
        xs.delete_payment(db, e, payment_id)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.payment.delete", "expense", str(e.id), {"payment_id": str(payment_id)})
    return _detail(db, e)


@router.post("/{expense_id}/attachments", status_code=201)
async def upload_attachment(expense_id: uuid.UUID, file: UploadFile = File(...), db: Session = Depends(tenant_db),
                            user: User = Depends(require_permission("expenses.write"))):
    e = _get(db, expense_id)
    data = await file.read()
    try:
        a = xs.add_attachment(db, user.tenant_id, user, e, file.filename or "justificatif",
                              file.content_type or "application/octet-stream", data)
    except xs.ExpenseError as err:
        _err(err)
    log_action(db, user, "expenses.attachment.add", "expense", str(e.id), {"filename": a.filename, "size": a.size})
    return _detail(db, e)
