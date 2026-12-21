"""Gestion des dépenses et des charges d'exploitation.

Principes :
- une dépense est constatée (charge) à sa date de dépense dès qu'elle est validée, payée ou non ;
  brouillons, dépenses en attente de validation et dépenses annulées ne comptent pas ;
- les paiements (décaissements) sont suivis à part : une dépense peut être réglée en plusieurs fois ;
- les montants sont convertis en HTG à la saisie (amount) ; le montant d'origine est conservé ;
- les achats de marchandises pour le stock ne sont PAS des charges d'exploitation : ils passent par
  Achats et deviennent coût des marchandises vendues au moment de la vente (IAS 2).
"""
from __future__ import annotations

import calendar
import statistics
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.i18n import get_lang, tr
from app.models.expense import (
    ExpenseAttachment,
    ExpenseBudget,
    ExpenseCategory,
    ExpensePayment,
    ExpenseRecurrence,
    ExpenseSettings,
    Payee,
)
from app.models.finance import (
    COUNTED_STATUSES,
    DEFAULT_EXPENSE_CATEGORIES,
    CashMovement,
    CashSession,
    Expense,
)
from app.services import cash_service
from app.services.pricing_service import local_today

STATUS_LABELS = {
    "draft": "Brouillon", "pending": "À valider", "validated": "Validée", "partial": "Partiellement payée",
    "paid": "Payée", "cancelled": "Annulée",
}
METHOD_LABELS = {
    "cash": "Espèces", "bank": "Virement / banque", "check": "Chèque", "card": "Carte", "moncash": "MonCash",
    "natcash": "NatCash", "mobile": "Mobile", "other": "Autre",
}
SOURCE_LABELS = {"cash_register": "Caisse", "bank": "Compte bancaire", "mobile_wallet": "Portefeuille mobile",
                 "other": "Autre"}
FREQ_LABELS = {"weekly": "Hebdomadaire", "monthly": "Mensuelle", "quarterly": "Trimestrielle", "yearly": "Annuelle"}
CURRENCIES = ("HTG", "USD", "EUR", "CAD", "DOP")
MAX_ATTACHMENT = 8 * 1024 * 1024
ATTACHMENT_TYPES = ("application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif")
# Ancienne nomenclature de Finance (avant le module) → nouvelle
OLD_CATEGORY = {
    "loyer": "location", "salaires": "personnel", "electricite": "energie", "carburant": "energie",
    "transport": "transport", "fournitures": "administration", "entretien": "maintenance",
    "telecom": "telecom", "taxes": "taxes", "banque": "services_financiers", "autre": "autre",
}


class ExpenseError(ValueError):
    """Règle de gestion non respectée : message affichable tel quel."""


def _f(v) -> float:
    return float(v or 0)


def _n(v, d: int = 0) -> str:
    """Nombre à la française : 12 345,6."""
    return f"{float(v or 0):,.{d}f}".replace(",", " ").replace(".", ",")


def _r(v: float) -> float:
    return round(v + 0.0, 2)


def counted(*extra):
    """Filtre des dépenses qui constituent une charge."""
    return [Expense.deleted_at.is_(None), Expense.status.in_(COUNTED_STATUSES), *extra]


def current_tenant(db: Session):
    if db.info.get("tenant_id"):
        return db.info["tenant_id"]
    v = db.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar()
    return uuid.UUID(v) if v else None


def month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y += d.year
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ---------------------------------------------------------------- mise en place

def settings_for(db: Session, tenant_id) -> ExpenseSettings:
    st = db.get(ExpenseSettings, tenant_id)
    if not st:
        st = ExpenseSettings(tenant_id=tenant_id, self_approval=True, budget_alert_pct=90, next_number=1)
        db.add(st)
        db.flush()
    return st


def ensure_setup(db: Session, tenant_id) -> None:
    """Catégories de départ (une seule fois par pharmacie) et réglages."""
    settings_for(db, tenant_id)
    if db.scalar(select(func.count(ExpenseCategory.id)).where(ExpenseCategory.tenant_id == tenant_id)):
        return
    for i, (code, name, nature, subs) in enumerate(DEFAULT_EXPENSE_CATEGORIES):
        c = ExpenseCategory(tenant_id=tenant_id, code=code, name=name, nature=nature, is_system=True,
                            sort_order=(i + 1) * 10)
        db.add(c)
        db.flush()
        for j, sub in enumerate(subs):
            db.add(ExpenseCategory(tenant_id=tenant_id, parent_id=c.id, code=f"{code}.{_slug(sub)}", name=sub,
                                   nature=nature, is_system=True, sort_order=(j + 1) * 10))
    db.flush()


def _slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return "_".join("".join(ch if ch.isalnum() else " " for ch in s).split())[:30] or "cat"


def categories(db: Session, tenant_id, *, include_inactive: bool = False) -> list[dict]:
    ensure_setup(db, tenant_id)
    rows = db.scalars(select(ExpenseCategory).order_by(ExpenseCategory.sort_order, ExpenseCategory.name)).all()
    tops = [c for c in rows if c.parent_id is None and (include_inactive or c.is_active)]
    out = []
    for c in tops:
        subs = [s for s in rows if s.parent_id == c.id and (include_inactive or s.is_active)]
        out.append({**_cat(c), "subcategories": [_cat(s) for s in subs]})
    return out


def _cat(c: ExpenseCategory) -> dict:
    return {"id": str(c.id), "code": c.code, "name": c.name, "nature": c.nature, "is_system": c.is_system,
            "is_active": c.is_active, "sort_order": c.sort_order}


def category_names(db: Session) -> dict[str, str]:
    return dict(db.execute(select(ExpenseCategory.code, ExpenseCategory.name)
                           .where(ExpenseCategory.parent_id.is_(None))).all())


def save_category(db: Session, tenant_id, data: dict, category_id=None) -> ExpenseCategory:
    ensure_setup(db, tenant_id)
    if category_id:
        c = db.get(ExpenseCategory, category_id)
        if not c:
            raise ExpenseError("Catégorie introuvable")
        for k in ("name", "nature", "is_active", "sort_order"):
            if data.get(k) is not None:
                setattr(c, k, data[k])
        db.flush()
        return c
    parent = None
    if data.get("parent_id"):
        parent = db.get(ExpenseCategory, data["parent_id"])
        if not parent or parent.parent_id is not None:
            raise ExpenseError("Une sous-catégorie se rattache à une catégorie principale")
    base = (f"{parent.code}." if parent else "") + _slug(data["name"])
    code, i = base, 2
    while db.scalar(select(ExpenseCategory.id).where(ExpenseCategory.code == code)):
        code, i = f"{base}_{i}", i + 1
    c = ExpenseCategory(tenant_id=tenant_id, parent_id=parent.id if parent else None, code=code, name=data["name"],
                        nature=data.get("nature") or (parent.nature if parent else "variable"),
                        sort_order=data.get("sort_order") or 500)
    db.add(c)
    db.flush()
    return c


# ---------------------------------------------------------------- taux et numérotation

def rate_for(db: Session, tenant_id, currency: str, given: float | None = None, on: date | None = None) -> float:
    if currency == "HTG":
        return 1.0
    if given and given > 0:
        return float(given)
    if currency == "USD":
        from app.services.dashboard_service import current_rate
        return float(current_rate(db, tenant_id, on)["htg_per_usd"])
    raise ExpenseError(f"Indiquez le taux de change HTG pour 1 {currency}")


def _next_number(db: Session, tenant_id, on: date) -> str:
    st = db.scalar(select(ExpenseSettings).where(ExpenseSettings.tenant_id == tenant_id).with_for_update())
    if not st:
        st = settings_for(db, tenant_id)
    n = st.next_number or 1
    st.next_number = n + 1
    db.flush()
    return f"DEP-{on.year}-{n:05d}"


# ---------------------------------------------------------------- dépenses

def _check_category(db: Session, code: str, subcategory_id) -> tuple[ExpenseCategory, ExpenseCategory | None]:
    cat = db.scalar(select(ExpenseCategory).where(ExpenseCategory.code == code, ExpenseCategory.parent_id.is_(None)))
    if not cat:
        raise ExpenseError("Catégorie inconnue")
    sub = None
    if subcategory_id:
        sub = db.get(ExpenseCategory, subcategory_id)
        if not sub or sub.parent_id != cat.id:
            raise ExpenseError("La sous-catégorie n'appartient pas à cette catégorie")
    return cat, sub


def needs_approval(st: ExpenseSettings, amount_htg: float) -> bool:
    return st.approval_threshold is not None and amount_htg >= float(st.approval_threshold)


def create(db: Session, tenant_id, user, data: dict, *, submit: bool = True, recurrence_id=None) -> Expense:
    ensure_setup(db, tenant_id)
    cat, sub = _check_category(db, data["category"], data.get("subcategory_id"))
    currency = (data.get("currency") or "HTG").upper()
    if currency not in CURRENCIES:
        raise ExpenseError("Devise non prise en charge")
    rate = rate_for(db, tenant_id, currency, data.get("exchange_rate"), data["expense_date"])
    amount_cur = float(data["amount"])
    e = Expense(
        tenant_id=tenant_id, number=_next_number(db, tenant_id, data["expense_date"]),
        expense_date=data["expense_date"], due_date=data.get("due_date") or data["expense_date"],
        category=cat.code, subcategory_id=sub.id if sub else None, description=data["description"].strip(),
        payee_id=data.get("payee_id"), amount_currency=amount_cur, currency=currency, exchange_rate=rate,
        amount=_r(amount_cur * rate), nature=data.get("nature") or (sub or cat).nature,
        payment_method=data.get("payment_method") or "cash", funding_source=data.get("funding_source"),
        warehouse_id=data.get("warehouse_id"), reference=data.get("reference"), notes=data.get("notes"),
        supplier_id=data.get("supplier_id"), status="draft", paid_amount=0, created_by=user.id if user else None,
        recurrence_id=recurrence_id,
    )
    db.add(e)
    db.flush()
    if submit:
        submit_expense(db, tenant_id, user, e)
    return e


def update(db: Session, tenant_id, user, e: Expense, data: dict) -> Expense:
    if e.status not in ("draft", "pending"):
        raise ExpenseError("Une dépense validée ne se modifie plus : annulez-la et saisissez-en une nouvelle "
                           "(seuls l'échéance, la référence, les notes et les justificatifs restent modifiables).")
    if "category" in data or "subcategory_id" in data:
        cat, sub = _check_category(db, data.get("category", e.category), data.get("subcategory_id", e.subcategory_id))
        e.category, e.subcategory_id = cat.code, sub.id if sub else None
    for k in ("expense_date", "due_date", "description", "payee_id", "nature", "payment_method", "funding_source",
              "warehouse_id", "reference", "notes", "supplier_id"):
        if k in data:
            setattr(e, k, data[k])
    if "amount" in data or "currency" in data or "exchange_rate" in data:
        e.currency = (data.get("currency") or e.currency).upper()
        e.exchange_rate = rate_for(db, tenant_id, e.currency, data.get("exchange_rate"), e.expense_date)
        e.amount_currency = float(data.get("amount", e.amount_currency))
        e.amount = _r(float(e.amount_currency) * float(e.exchange_rate))
    if e.status == "pending":   # montant modifié : la validation est redemandée selon le seuil
        e.status = "draft"
        submit_expense(db, tenant_id, user, e)
    db.flush()
    return e


def update_after_validation(e: Expense, data: dict) -> Expense:
    for k in ("due_date", "reference", "notes"):
        if k in data:
            setattr(e, k, data[k])
    return e


def submit_expense(db: Session, tenant_id, user, e: Expense) -> Expense:
    if e.status != "draft":
        raise ExpenseError("Seul un brouillon peut être soumis")
    st = settings_for(db, tenant_id)
    e.submitted_at = datetime.now(UTC)
    e.rejection_reason = None
    can_approve = user is not None and _has(user, "expenses.approve")
    if needs_approval(st, float(e.amount)) and not (can_approve and st.self_approval):
        e.status = "pending"
    else:
        e.status = "validated"
        e.approved_by = user.id if (user is not None and needs_approval(st, float(e.amount))) else None
        e.approved_at = datetime.now(UTC) if e.approved_by else None
    db.flush()
    return e


def _has(user, perm: str) -> bool:
    from app.core.permissions import permissions_for_roles
    return perm in permissions_for_roles(list(getattr(user, "roles", None) or []))


def approve(db: Session, tenant_id, user, e: Expense) -> Expense:
    if e.status != "pending":
        raise ExpenseError("Cette dépense n'attend pas de validation")
    st = settings_for(db, tenant_id)
    if e.created_by == user.id and not st.self_approval:
        raise ExpenseError("Une autre personne habilitée doit valider cette dépense (auto-validation désactivée)")
    e.status, e.approved_by, e.approved_at = "validated", user.id, datetime.now(UTC)
    db.flush()
    return e


def reject(db: Session, user, e: Expense, reason: str) -> Expense:
    if e.status != "pending":
        raise ExpenseError("Cette dépense n'attend pas de validation")
    e.status, e.rejection_reason = "draft", reason
    db.flush()
    return e


def cancel(db: Session, e: Expense, reason: str) -> Expense:
    if e.status == "cancelled":
        raise ExpenseError("Dépense déjà annulée")
    if _f(e.paid_amount) > 0:
        raise ExpenseError("Cette dépense a des paiements : supprimez-les d'abord (ou gardez-la et notez l'écart)")
    e.status, e.cancel_reason = "cancelled", reason
    db.flush()
    return e


def _refresh_paid(db: Session, e: Expense) -> None:
    paid = _f(db.scalar(select(func.coalesce(func.sum(ExpensePayment.amount), 0))
                        .where(ExpensePayment.expense_id == e.id)))
    last = db.scalar(select(func.max(ExpensePayment.paid_on)).where(ExpensePayment.expense_id == e.id))
    e.paid_amount, e.payment_date = _r(paid), last
    if e.status in ("validated", "partial", "paid"):
        e.status = "paid" if paid >= _f(e.amount) - 0.01 else ("partial" if paid > 0 else "validated")


def pay(db: Session, tenant_id, user, e: Expense, data: dict) -> ExpensePayment:
    if e.status not in ("validated", "partial"):
        raise ExpenseError("Seule une dépense validée et non soldée peut être payée"
                           + (" (en attente de validation)" if e.status == "pending" else ""))
    currency = (data.get("currency") or e.currency).upper()
    amount_cur = float(data["amount"])
    if currency == e.currency:
        rate = float(e.exchange_rate)
    else:
        rate = rate_for(db, tenant_id, currency, data.get("exchange_rate"), data.get("paid_on"))
    amount_htg = _r(amount_cur * rate)
    remaining = _f(e.amount) - _f(e.paid_amount)
    if amount_htg > remaining + 0.5:
        raise ExpenseError(f"Paiement supérieur au reste à payer ({_n(remaining, 2)} HTG)")
    method, source = data["method"], data["source"]
    session = None
    if source == "cash_register":
        if method != "cash":
            raise ExpenseError("Un paiement depuis la caisse se fait en espèces")
        if not data.get("cash_session_id"):
            raise ExpenseError("Choisissez la caisse ouverte d'où sortent les espèces")
        session = cash_service.get_open_session(db, data["cash_session_id"])
    p = ExpensePayment(tenant_id=tenant_id, expense_id=e.id, paid_on=data.get("paid_on") or local_today(),
                       amount=amount_htg, amount_currency=amount_cur, currency=currency, exchange_rate=rate,
                       method=method, source=source, source_label=data.get("source_label"),
                       cash_session_id=session.id if session else None, reference=data.get("reference"),
                       created_by=user.id if user else None)
    db.add(p)
    db.flush()
    if session:
        m = cash_service.add_movement(db, session, direction="out", amount=amount_htg,
                                      reason=f"Dépense {e.number} : {e.description}"[:255],
                                      user_id=user.id if user else None, expense_id=e.id)
        p.cash_movement_id = m.id
        if not e.cash_session_id:
            e.cash_session_id = session.id
    _refresh_paid(db, e)
    db.flush()
    return p


def delete_payment(db: Session, e: Expense, payment_id) -> None:
    p = db.get(ExpensePayment, payment_id)
    if not p or p.expense_id != e.id:
        raise ExpenseError("Paiement introuvable")
    if p.cash_movement_id:
        m = db.get(CashMovement, p.cash_movement_id)
        if m:
            s = db.get(CashSession, m.session_id)
            if s and s.status != "open":
                raise ExpenseError("La caisse de ce paiement est clôturée : le paiement ne peut plus être supprimé")
            db.delete(m)
    db.delete(p)
    db.flush()
    _refresh_paid(db, e)
    db.flush()


def add_attachment(db: Session, tenant_id, user, e: Expense, filename: str, content_type: str,
                   data: bytes) -> ExpenseAttachment:
    if len(data) > MAX_ATTACHMENT:
        raise ExpenseError("Fichier trop lourd (8 Mo au maximum)")
    if content_type not in ATTACHMENT_TYPES:
        raise ExpenseError("Formats acceptés : PDF, JPEG, PNG, WebP, HEIC")
    a = ExpenseAttachment(tenant_id=tenant_id, expense_id=e.id, filename=filename[:200], content_type=content_type,
                          size=len(data), data=data, uploaded_by=user.id if user else None)
    db.add(a)
    db.flush()
    return a


def quick_paid_expense(db: Session, tenant_id, user, data: dict) -> Expense:
    """Saisie rapide depuis Finance (ancien formulaire) : dépense validée et payée en une fois."""
    cat = OLD_CATEGORY.get(data["category"], data["category"])
    method = {"mobile": "moncash"}.get(data["payment_method"], data["payment_method"])
    e = create(db, tenant_id, user, {**data, "category": cat, "payment_method": method}, submit=False)
    e.status, e.approved_at = "validated", datetime.now(UTC)
    src = "cash_register" if data.get("cash_session_id") else {"cash": "other", "moncash": "mobile_wallet"}.get(
        method, "bank")
    pay(db, tenant_id, user, e, {"amount": float(e.amount_currency), "method": method, "source": src,
                                 "cash_session_id": data.get("cash_session_id"), "paid_on": e.expense_date,
                                 "reference": data.get("reference")})
    return e


# ---------------------------------------------------------------- récurrences

def _step(d: date, freq: str) -> date:
    return {"weekly": lambda: d + timedelta(days=7), "monthly": lambda: add_months(d, 1),
            "quarterly": lambda: add_months(d, 3), "yearly": lambda: add_months(d, 12)}[freq]()


def occurrences(r: ExpenseRecurrence, first: date, last: date) -> list[date]:
    out, d = [], r.next_date
    while d <= last and (r.end_date is None or d <= r.end_date):
        if d >= first:
            out.append(d)
        d = _step(d, r.frequency)
    return out


def generate_due(db: Session, tenant_id, today: date | None = None) -> int:
    """Crée les dépenses des récurrences arrivées à échéance (rattrape les échéances manquées). Idempotent."""
    today = today or local_today()
    n = 0
    for r in db.scalars(select(ExpenseRecurrence).where(ExpenseRecurrence.is_active.is_(True),
                                                        ExpenseRecurrence.next_date <= today)
                        .with_for_update(skip_locked=True)):
        while r.next_date <= today and (r.end_date is None or r.next_date <= r.end_date):
            d = r.next_date
            exists = db.scalar(select(Expense.id).where(Expense.recurrence_id == r.id, Expense.expense_date == d,
                                                        Expense.deleted_at.is_(None)))
            if not exists:
                e = create(db, tenant_id, None, {
                    "expense_date": d, "due_date": d + timedelta(days=r.due_days), "category": r.category,
                    "subcategory_id": r.subcategory_id, "description": r.description, "payee_id": r.payee_id,
                    "amount": float(r.amount_currency), "currency": r.currency, "nature": r.nature,
                    "payment_method": r.payment_method, "warehouse_id": r.warehouse_id,
                }, submit=False, recurrence_id=r.id)
                e.created_by = r.created_by
                if r.auto_validate:
                    e.status, e.approved_at = "validated", datetime.now(UTC)
                n += 1
            r.next_date = _step(d, r.frequency)
        if r.end_date and r.next_date > r.end_date:
            r.is_active = False
    db.flush()
    return n


def recurrence_monthly_cost(r: ExpenseRecurrence, rate: float) -> float:
    per = {"weekly": 52 / 12, "monthly": 1, "quarterly": 1 / 3, "yearly": 1 / 12}[r.frequency]
    return float(r.amount_currency) * rate * per


# ---------------------------------------------------------------- analyses

def _monthly_totals(db: Session, first: date, last: date, warehouse_id=None, by: str = "category") -> dict:
    """{(année, mois): {clé: montant}} des charges constatées."""
    col = getattr(Expense, by)
    yr, mo = func.extract("year", Expense.expense_date), func.extract("month", Expense.expense_date)
    q = (select(yr, mo, col, func.sum(Expense.amount))
         .where(*counted(Expense.expense_date >= first, Expense.expense_date <= last))
         .group_by(yr, mo, col))
    if warehouse_id:
        q = q.where(Expense.warehouse_id == warehouse_id)
    out: dict = defaultdict(lambda: defaultdict(float))
    for y, m, k, a in db.execute(q):
        out[(int(y), int(m))][k] += _f(a)
    return out


def budgets_for(db: Session, year: int, month: int, warehouse_id=None) -> dict[str, float]:
    q = select(ExpenseBudget.category, func.sum(ExpenseBudget.amount)).where(
        ExpenseBudget.year == year, ExpenseBudget.month == month).group_by(ExpenseBudget.category)
    q = q.where(ExpenseBudget.warehouse_id == warehouse_id) if warehouse_id else q
    return {c: _f(a) for c, a in db.execute(q)}


def budget_vs_actual(db: Session, first: date, last: date, warehouse_id=None) -> dict:
    names = category_names(db)
    months = []
    d = date(first.year, first.month, 1)
    while d <= last:
        months.append((d.year, d.month))
        d = add_months(d, 1)
    actual = _monthly_totals(db, date(first.year, first.month, 1), month_bounds(last.year, last.month)[1], warehouse_id)
    rows: dict[str, dict] = {}
    for y, m in months:
        for c, b in budgets_for(db, y, m, warehouse_id).items():
            rows.setdefault(c, {"budget": 0.0, "actual": 0.0})["budget"] += b
        for c, a in actual.get((y, m), {}).items():
            rows.setdefault(c, {"budget": 0.0, "actual": 0.0})["actual"] += a
    out = []
    for c, v in rows.items():
        gap = v["actual"] - v["budget"]
        out.append({"category": c, "label": names.get(c, c), "budget": _r(v["budget"]), "actual": _r(v["actual"]),
                    "gap": _r(gap), "pct": round(v["actual"] / v["budget"] * 100, 1) if v["budget"] else None})
    out.sort(key=lambda r: -r["actual"])
    tb, ta = sum(r["budget"] for r in out), sum(r["actual"] for r in out)
    return {"rows": out, "budget": _r(tb), "actual": _r(ta), "gap": _r(ta - tb),
            "pct": round(ta / tb * 100, 1) if tb else None, "months": [f"{y}-{m:02d}" for y, m in months]}


def forecast(db: Session, tenant_id, months: int = 3, today: date | None = None, warehouse_id=None) -> dict:
    """Prévision des charges des prochains mois par catégorie : échéances récurrentes connues
    + part variable estimée sur l'historique (moyenne pondérée, saison annuelle dès 13 mois)."""
    today = today or local_today()
    names = category_names(db)
    start_hist = add_months(date(today.year, today.month, 1), -24)
    hist_end = date(today.year, today.month, 1) - timedelta(days=1)
    hist = _monthly_totals(db, start_hist, hist_end, warehouse_id)
    # Part des récurrences dans l'historique (pour ne pas la compter deux fois)
    rec_hist: dict = defaultdict(lambda: defaultdict(float))
    yr, mo = func.extract("year", Expense.expense_date), func.extract("month", Expense.expense_date)
    q = (select(yr, mo, Expense.category, func.sum(Expense.amount))
         .where(*counted(Expense.recurrence_id.is_not(None), Expense.expense_date >= start_hist,
                         Expense.expense_date <= hist_end)).group_by(yr, mo, Expense.category))
    for y, m, c, a in db.execute(q.where(Expense.warehouse_id == warehouse_id) if warehouse_id else q):
        rec_hist[(int(y), int(m))][c] += _f(a)
    keys = [((d := add_months(date(today.year, today.month, 1), -i)).year, d.month) for i in range(1, 25)]
    have = [k for k in keys if k in hist]
    n_hist = len(have) and (keys.index(have[-1]) + 1)   # nombre de mois depuis la première dépense
    rates = {}
    recs = db.scalars(select(ExpenseRecurrence).where(ExpenseRecurrence.is_active.is_(True))).all()
    if warehouse_id:
        recs = [r for r in recs if r.warehouse_id == warehouse_id]
    cats = set(names) | {c for v in hist.values() for c in v}
    result_months = []
    by_cat: dict[str, list] = defaultdict(list)
    for i in range(months):
        nm = add_months(date(today.year, today.month, 1), i + 1)   # à partir du mois prochain
        mf, ml = month_bounds(nm.year, nm.month)
        known: dict[str, float] = defaultdict(float)
        for r in recs:
            if r.currency not in rates:
                rates[r.currency] = rate_for(db, tenant_id, r.currency) if r.currency in ("HTG", "USD") else 0.0
            known[r.category] += len(occurrences(r, mf, ml)) * float(r.amount_currency) * (rates[r.currency] or 0)
        total = low = high = 0.0
        for c in cats:
            series = [hist.get(k, {}).get(c, 0.0) - rec_hist.get(k, {}).get(c, 0.0) for k in keys[:max(n_hist, 1)]]
            series = [max(0.0, v) for v in series]
            last3, last6 = series[:3], series[:6]
            base = (0.6 * statistics.fmean(last3) + 0.4 * statistics.fmean(last6)) if last3 else 0.0
            if n_hist >= 13:   # saison : même mois l'an dernier comparé à la moyenne de l'année
                year_vals = [hist.get(k, {}).get(c, 0.0) for k in keys[:12]]
                avg = statistics.fmean(year_vals) if year_vals else 0
                same = hist.get((mf.year - 1, mf.month), {}).get(c, 0.0)
                if avg > 0:
                    base *= min(1.3, max(0.7, same / avg if same else 1))
            sd = statistics.pstdev(last6) if len(last6) >= 2 else base * 0.25
            value = known.get(c, 0.0) + base
            if value <= 0:
                continue
            by_cat[c].append(_r(value))
            total, low, high = total + value, low + max(0, value - sd), high + value + sd
        result_months.append({"month": f"{mf.year}-{mf.month:02d}", "total": _r(total), "low": _r(low),
                              "high": _r(high), "recurring": _r(sum(known.values()))})
    return {
        "months": result_months, "history_months": n_hist,
        "method": "Récurrences connues + moyenne pondérée des 3 et 6 derniers mois"
                  + (" + saison annuelle" if n_hist >= 13 else ""),
        "by_category": sorted(({"category": c, "label": names.get(c, c), "values": v, "total": _r(sum(v))}
                               for c, v in by_cat.items()), key=lambda r: -r["total"]),
    }


def anomalies(db: Session, tenant_id, today: date | None = None) -> list[dict]:
    today = today or local_today()
    st = settings_for(db, tenant_id)
    names = category_names(db)
    payees = dict(db.execute(select(Payee.id, Payee.name)).all())
    out: list[dict] = []
    recent = db.scalars(select(Expense).where(*counted(Expense.expense_date >= today - timedelta(days=60)))
                        .order_by(Expense.expense_date.desc())).all()
    # 1. Montant inhabituel pour sa catégorie (ou sous-catégorie)
    for e in recent:
        f = [Expense.subcategory_id == e.subcategory_id] if e.subcategory_id else [Expense.category == e.category]
        hist = [_f(a) for (a,) in db.execute(select(Expense.amount).where(*counted(
            *f, Expense.id != e.id, Expense.expense_date >= e.expense_date - timedelta(days=365),
            Expense.expense_date < e.expense_date, Expense.recurrence_id.is_(None))))]
        if len(hist) >= 4 and _f(e.amount) >= 2000:
            med = statistics.median(hist)
            if med > 0 and _f(e.amount) > 3 * med:
                out.append({"code": "unusual_amount", "severity": "warning", "expense_id": str(e.id),
                            "title": f"Montant inhabituel : {e.number} ({names.get(e.category, e.category)})",
                            "detail": f"{_n(_f(e.amount))} HTG, soit {_n(_f(e.amount) / med, 1)} fois le montant "
                                      f"habituel ({_n(med)} HTG)."})
    # 2. Doublon possible : même bénéficiaire (ou même libellé) et même montant à 3 jours au plus
    seen = set()
    for e in recent:
        for o in recent:
            if o.id == e.id or (o.id, e.id) in seen or abs((o.expense_date - e.expense_date).days) > 3:
                continue
            same_who = (e.payee_id and e.payee_id == o.payee_id) or (
                not e.payee_id and e.description.strip().lower() == o.description.strip().lower())
            if same_who and abs(_f(e.amount) - _f(o.amount)) < 0.01 and not (e.recurrence_id and o.recurrence_id):
                seen.add((e.id, o.id))
                who = payees.get(e.payee_id) or e.description
                out.append({"code": "duplicate", "severity": "warning", "expense_id": str(e.id),
                            "title": f"Doublon possible : {e.number} et {o.number}",
                            "detail": f"{who}, {_n(_f(e.amount))} HTG, à {abs((o.expense_date - e.expense_date).days)}"
                                      " jour(s) d'écart."})
    # 3. Hausse d'une catégorie : dernier mois complet comparé aux 3 précédents
    lm_last = date(today.year, today.month, 1) - timedelta(days=1)
    lm_first = date(lm_last.year, lm_last.month, 1)
    tot = _monthly_totals(db, add_months(lm_first, -3), lm_last)
    prev_keys = [((d := add_months(lm_first, -i)).year, d.month) for i in (1, 2, 3)]
    full_history = (first_expense_date(db) or today) <= add_months(lm_first, -3)   # pas de mois incomplet
    for c, v in (tot.get((lm_first.year, lm_first.month), {}) if full_history else {}).items():
        prev = [tot.get(k, {}).get(c, 0.0) for k in prev_keys]
        avg = statistics.fmean(prev)
        if avg > 0 and v > avg * 1.25 and v - avg >= 5000:
            out.append({"code": "category_jump", "severity": "info", "category": c,
                        "title": f"Hausse des dépenses : {names.get(c, c)}",
                        "detail": f"{_n(v)} HTG en {_month_label(lm_first)}, +{(v / avg - 1) * 100:.0f} % par rapport "
                                  f"à la moyenne des 3 mois précédents ({_n(avg)} HTG)."})
    # 4. Sans justificatif au-delà du seuil
    if st.receipt_required_above is not None:
        with_att = {i for (i,) in db.execute(select(ExpenseAttachment.expense_id).distinct())}
        missing = [e for e in db.scalars(select(Expense).where(*counted(
            Expense.amount >= st.receipt_required_above, Expense.expense_date >= today - timedelta(days=90))))
            if e.id not in with_att]
        for e in missing[:30]:
            out.append({"code": "missing_receipt", "severity": "info", "expense_id": str(e.id),
                        "title": f"Justificatif manquant : {e.number}",
                        "detail": f"{e.description}, {_n(_f(e.amount))} HTG."})
    return out


def first_expense_date(db: Session) -> date | None:
    return db.scalar(select(func.min(Expense.expense_date)).where(*counted()))


_MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"]


def _month_label(d: date) -> str:
    if get_lang() == "en":
        return f"{_MONTHS_EN[d.month - 1]} {d.year}"
    return ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
            "novembre", "décembre"][d.month - 1] + f" {d.year}"


def overdue(db: Session, today: date | None = None, horizon: int = 0) -> list[Expense]:
    today = today or local_today()
    return db.scalars(select(Expense).where(*counted(Expense.status != "paid",
                                                     Expense.due_date <= today + timedelta(days=horizon)))
                      .order_by(Expense.due_date)).all()


def pnl(db: Session, tenant_id, first: date, last: date, warehouse_id=None) -> dict:
    """Compte de résultat simplifié : CA net − coût des marchandises vendues = marge brute ;
    − charges d'exploitation constatées = résultat d'exploitation."""
    from app.models.pos import PosSale
    from app.models.procurement import GoodsReceipt, GoodsReceiptLine
    from app.services.dashboard_service import _daily_series, _day_start, _sale_filters
    series = _daily_series(db, tenant_id, warehouse_id, first, last)
    net_lines = sum(d["net_revenue"] for d in series)
    cogs = sum(d["cost"] for d in series)
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    discounts = _f(db.scalar(select(func.coalesce(func.sum(PosSale.discount), 0))
                             .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start,
                                    PosSale.sold_at < end)))
    revenue = net_lines - discounts
    gross = revenue - cogs
    names = category_names(db)
    q = (select(Expense.category, Expense.nature, func.sum(Expense.amount))
         .where(*counted(Expense.expense_date >= first, Expense.expense_date <= last))
         .group_by(Expense.category, Expense.nature))
    if warehouse_id:
        q = q.where(Expense.warehouse_id == warehouse_id)
    by_cat: dict[str, float] = defaultdict(float)
    fixed = variable = 0.0
    for c, nat, a in db.execute(q):
        by_cat[c] += _f(a)
        if nat == "fixed":
            fixed += _f(a)
        else:
            variable += _f(a)
    opex = fixed + variable
    result = gross - opex
    gq = (select(func.coalesce(func.sum(GoodsReceiptLine.quantity_received * GoodsReceiptLine.unit_cost), 0))
          .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
          .where(GoodsReceipt.received_at >= first, GoodsReceipt.received_at <= last))
    purchases = _f(db.scalar(gq))
    gm_rate = gross / revenue if revenue else None
    return {
        "from": first.isoformat(), "to": last.isoformat(),
        "revenue": _r(revenue), "cost_of_goods": _r(cogs), "gross_margin": _r(gross),
        "gross_margin_pct": round(gm_rate * 100, 2) if gm_rate is not None else None,
        "expenses": [{"category": c, "label": names.get(c, c), "amount": _r(a)}
                     for c, a in sorted(by_cat.items(), key=lambda x: -x[1])],
        "operating_expenses": _r(opex), "fixed_expenses": _r(fixed), "variable_expenses": _r(variable),
        "operating_result": _r(result),
        "operating_margin_pct": round(result / revenue * 100, 2) if revenue else None,
        "break_even_revenue": _r(fixed / gm_rate) if gm_rate and gm_rate > 0 else None,
        "purchases_received": _r(purchases),
        "note": "Avant amortissements, intérêts et impôts sur le résultat. Les achats de marchandises entrent en "
                "stock et ne deviennent une charge qu'à la vente (coût des marchandises vendues).",
    }


def insights(db: Session, tenant_id, today: date | None = None) -> list[dict]:
    """Observations du copilote financier, calculées sur les données (aucune donnée inventée)."""
    today = today or local_today()
    names = category_names(db)
    out = []
    cur_first = date(today.year, today.month, 1)
    lm_last = cur_first - timedelta(days=1)
    lm_first = date(lm_last.year, lm_last.month, 1)
    pm_first = add_months(lm_first, -1)
    tot = _monthly_totals(db, pm_first, lm_last)
    lm, pm = tot.get((lm_first.year, lm_first.month), {}), tot.get((pm_first.year, pm_first.month), {})
    full = (first_expense_date(db) or today) <= pm_first
    moves = [(c, v, pm.get(c, 0.0)) for c, v in lm.items() if pm.get(c, 0.0) > 0] if full else []
    moves = [m for m in moves if abs(m[1] - m[2]) >= 3000]
    if moves:
        c, v, p = max(moves, key=lambda m: m[1] / m[2])
        if v > p:
            out.append({"kind": "trend", "tone": "warn", "title": f"Augmentation : {names.get(c, c)}",
                        "text": f"Les dépenses « {names.get(c, c)} » ont augmenté de {(v / p - 1) * 100:.0f} % en "
                                f"{_month_label(lm_first)} par rapport au mois précédent ({_n(p)} → {_n(v)} HTG)."
                                })
        c, v, p = min(moves, key=lambda m: m[1] / m[2])
        if v < p * 0.9:
            out.append({"kind": "trend", "tone": "ok", "title": f"Baisse : {names.get(c, c)}",
                        "text": f"« {names.get(c, c)} » en baisse de {(1 - v / p) * 100:.0f} % sur le mois "
                                f"({_n(p)} → {_n(v)} HTG)."})
    due = overdue(db, today, horizon=7)
    if due:
        rest = sum(_f(e.amount) - _f(e.paid_amount) for e in due)
        late = [e for e in due if e.due_date and e.due_date < today]
        out.append({"kind": "due", "tone": "hot" if late else "warn", "title": "Échéances à surveiller",
                    "text": f"{_n(rest)} HTG de dépenses impayées arrivent à échéance d'ici 7 jours"
                            
                            + (f", dont {len(late)} déjà en retard." if late else ".")})
    p = pnl(db, tenant_id, lm_first, lm_last)
    if p["operating_expenses"] > 0:
        gain = p["operating_expenses"] * 0.10
        out.append({"kind": "optimisation", "tone": "info", "title": "Levier de rentabilité",
                    "text": f"Réduire de 10 % les charges d'exploitation de {_month_label(lm_first)} "
                            f"({_n(p['operating_expenses'])} HTG) aurait augmenté le résultat de {_n(gain)} HTG, "
                            "toutes choses égales par ailleurs."})
        if p["break_even_revenue"]:
            out.append({"kind": "seuil", "tone": "info", "title": "Seuil de rentabilité",
                        "text": f"Avec {_n(p['fixed_expenses'])} HTG de charges fixes et une marge brute de "
                                f"{_n(p['gross_margin_pct'], 1)} %, le chiffre d'affaires doit atteindre "
                                f"{_n(p['break_even_revenue'])} HTG par mois pour couvrir les charges fixes."
                                })
    cur = budget_vs_actual(db, cur_first, month_bounds(today.year, today.month)[1])
    over = [r for r in cur["rows"] if r["pct"] and r["pct"] >= 100]
    if over:
        out.append({"kind": "budget", "tone": "hot", "title": "Budget dépassé",
                    "text": "Budget du mois dépassé pour : " + ", ".join(
                        f"{tr(r['label'])} ({r['pct']:.0f} %)" for r in over[:4]) + "."})
    return out


def dashboard(db: Session, tenant_id, year: int, month: int, warehouse_id=None) -> dict:
    generate_due(db, tenant_id)
    first, last = month_bounds(year, month)
    names = category_names(db)
    wf = [Expense.warehouse_id == warehouse_id] if warehouse_id else []
    rows = db.execute(select(Expense.category, Expense.nature, func.sum(Expense.amount), func.sum(Expense.paid_amount))
                      .where(*counted(Expense.expense_date >= first, Expense.expense_date <= last, *wf))
                      .group_by(Expense.category, Expense.nature)).all()
    total = sum(_f(r[2]) for r in rows)
    paid = sum(_f(r[3]) for r in rows)
    fixed = sum(_f(r[2]) for r in rows if r[1] == "fixed")
    budgets = budgets_for(db, year, month, warehouse_id)
    by_cat: dict[str, float] = defaultdict(float)
    for c, _n, a, _p in rows:
        by_cat[c] += _f(a)
    categories_out = sorted(({"category": c, "label": names.get(c, c), "amount": _r(a),
                              "budget": _r(budgets.get(c, 0.0)),
                              "pct_budget": round(a / budgets[c] * 100, 1) if budgets.get(c) else None}
                             for c, a in by_cat.items()), key=lambda r: -r["amount"])
    for c, b in budgets.items():
        if c not in by_cat:
            categories_out.append({"category": c, "label": names.get(c, c), "amount": 0.0, "budget": _r(b),
                                   "pct_budget": 0.0})
    hist_first = add_months(first, -11)
    tot = _monthly_totals(db, hist_first, last, warehouse_id)
    monthly = []
    for i in range(12):
        d = add_months(hist_first, i)
        monthly.append({"month": f"{d.year}-{d.month:02d}", "actual": _r(sum(tot.get((d.year, d.month), {}).values())),
                        "budget": _r(sum(budgets_for(db, d.year, d.month, warehouse_id).values()))})
    pay_q = (select(ExpensePayment.method, func.sum(ExpensePayment.amount))
             .join(Expense, Expense.id == ExpensePayment.expense_id)
             .where(ExpensePayment.paid_on >= first, ExpensePayment.paid_on <= last, Expense.deleted_at.is_(None), *wf)
             .group_by(ExpensePayment.method))
    outflows = [{"method": m, "label": METHOD_LABELS.get(m, m), "amount": _r(_f(a))} for m, a in db.execute(pay_q)]
    due = overdue(db, horizon=14)
    if warehouse_id:
        due = [e for e in due if e.warehouse_id == warehouse_id]
    today = local_today()
    pending = db.scalar(select(func.count(Expense.id)).where(Expense.deleted_at.is_(None), Expense.status == "pending"))
    drafts = db.scalar(select(func.count(Expense.id)).where(Expense.deleted_at.is_(None), Expense.status == "draft"))
    budget_total = sum(budgets.values())
    return {
        "year": year, "month": month, "label": _month_label(first).capitalize(),
        "kpis": {"total": _r(total), "paid": _r(paid), "unpaid": _r(total - paid), "budget": _r(budget_total),
                 "fixed": _r(fixed), "variable": _r(total - fixed),
                 "execution_pct": round(total / budget_total * 100, 1) if budget_total else None,
                 "pending_approval": int(pending or 0), "drafts": int(drafts or 0)},
        "by_category": categories_out, "monthly": monthly, "outflows": outflows,
        "due": [{**brief(e, names), "overdue": bool(e.due_date and e.due_date < today)} for e in due[:12]],
        "due_total": _r(sum(_f(e.amount) - _f(e.paid_amount) for e in due)),
        "pnl": pnl(db, tenant_id, first, last, warehouse_id),
        "insights": insights(db, tenant_id),
        "anomalies": anomalies(db, tenant_id)[:10],
    }


def brief(e: Expense, names: dict | None = None) -> dict:
    return {"id": str(e.id), "number": e.number, "expense_date": e.expense_date.isoformat(),
            "due_date": e.due_date.isoformat() if e.due_date else None, "description": e.description,
            "category": e.category, "category_label": (names or {}).get(e.category, e.category),
            "amount": _f(e.amount), "paid_amount": _f(e.paid_amount), "remaining": _r(_f(e.amount) - _f(e.paid_amount)),
            "status": e.status}


def search_filter(q: str):
    like = f"%{q.strip()}%"
    return or_(Expense.description.ilike(like), Expense.number.ilike(like), Expense.reference.ilike(like))
