"""Finance : dépenses et synthèse de période."""
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.finance import EXPENSE_CATEGORIES, CashMovement, CashSession, Expense
from app.models.user import User
from app.schemas.finance import ExpenseCreate, ExpenseOut
from app.schemas.pagination import Page
from app.services import cash_service, finance_service
from app.services.dashboard_service import local_now

router = APIRouter(prefix="/finance", tags=["finance"])


@router.get("/summary")
def summary(
    db: Session = Depends(tenant_db), user: User = Depends(require_permission("finance.read")),
    date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
):
    today = local_now().date()
    last = date_to or today
    first = date_from or (last - timedelta(days=29))
    if (last - first).days > 366:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Période limitée à un an")
    return finance_service.period_summary(db, user.tenant_id, first, last)


@router.get("/expense-categories")
def categories(_: User = Depends(require_permission("finance.read"))):
    return list(EXPENSE_CATEGORIES)


@router.get("/expenses", response_model=Page[ExpenseOut])
def list_expenses(
    db: Session = Depends(tenant_db), _: User = Depends(require_permission("finance.read")),
    date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
    category: str | None = None,
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    base = select(Expense).where(Expense.deleted_at.is_(None), Expense.status != "cancelled")
    if date_from:
        base = base.where(Expense.expense_date >= date_from)
    if date_to:
        base = base.where(Expense.expense_date <= date_to)
    if category:
        base = base.where(Expense.category == category)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = db.scalars(base.order_by(Expense.expense_date.desc(), Expense.created_at.desc())
                       .offset((page - 1) * size).limit(size)).all()
    return Page[ExpenseOut](items=items, total=total, page=page, size=size, pages=(total + size - 1) // size)


@router.post("/expenses", response_model=ExpenseOut, status_code=201)
def create_expense(payload: ExpenseCreate, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("finance.write"))):
    from app.services import expense_service
    try:
        e = expense_service.quick_paid_expense(db, user.tenant_id, user, payload.model_dump())
    except (cash_service.CashError, expense_service.ExpenseError) as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err))
    log_action(db, user, "finance.expense.create", "expense", str(e.id), payload.model_dump())
    return e


@router.delete("/expenses/{expense_id}", status_code=204)
def delete_expense(expense_id: uuid.UUID, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("finance.write"))):
    e = db.get(Expense, expense_id)
    if not e or e.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dépense introuvable")
    if e.cash_session_id:
        s = db.get(CashSession, e.cash_session_id)
        if s and s.status == "closed":
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Dépense payée depuis une caisse déjà clôturée : elle ne peut plus être supprimée")
        for m in db.scalars(select(CashMovement).where(CashMovement.expense_id == e.id)):
            db.delete(m)
    from app.models.expense import ExpensePayment
    for p in db.scalars(select(ExpensePayment).where(ExpensePayment.expense_id == e.id)):
        db.delete(p)
    e.deleted_at = func.now()
    log_action(db, user, "finance.expense.delete", "expense", str(e.id), {"amount": float(e.amount)})
