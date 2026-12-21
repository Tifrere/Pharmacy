"""Simulation financière : projection sur 6 à 36 mois d'un scénario comparé à la tendance actuelle.

Base : moyenne mensuelle des derniers mois complets (CA HT après remises, coût des ventes, charges par
catégorie), corrigée de la saisonnalité mensuelle quand un an d'historique existe (CA du même mois l'an dernier /
moyenne des 12 mois, rétréci de moitié et borné).

Leviers : volume, prix de vente (avec élasticité facultative), coût d'achat, part des achats payés en USD et
variation du taux HTG/USD, croissance annuelle, variation des charges, charges nouvelles, nouvelles activités
(nouveau site, service) avec montée en charge, investissements ponctuels. Tout est en HTG.

Les résultats sont des projections arithmétiques sur des hypothèses saisies : à présenter comme telles.
"""
from __future__ import annotations

from datetime import date, timedelta

from pydantic import BaseModel, Field

from app.core.i18n import get_lang
from app.services.finance_service import period_summary
from app.services.pricing_service import local_today

MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


class ExtraCost(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    amount: float = Field(ge=0, le=1e10)
    from_month: int = Field(1, ge=1, le=36)


class Investment(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    amount: float = Field(ge=0, le=1e11)
    month: int = Field(1, ge=1, le=36)


class NewActivity(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    monthly_revenue: float = Field(ge=0, le=1e10)
    margin_pct: float = Field(30, ge=-100, le=100)
    monthly_costs: float = Field(0, ge=0, le=1e10)
    from_month: int = Field(1, ge=1, le=36)
    ramp_months: int = Field(3, ge=0, le=24)


class ScenarioParams(BaseModel):
    horizon: int = Field(12, ge=6, le=36)
    base_months: int = Field(3, ge=1, le=12)
    volume_pct: float = Field(0, ge=-90, le=500)
    price_pct: float = Field(0, ge=-90, le=500)
    elasticity: float = Field(0, ge=-5, le=0)
    cost_pct: float = Field(0, ge=-90, le=500)
    usd_share_pct: float = Field(0, ge=0, le=100)
    fx_pct: float = Field(0, ge=-90, le=500)
    growth_pct_year: float = Field(0, ge=-90, le=500)
    expense_pct: float = Field(0, ge=-90, le=500)
    extra_costs: list[ExtraCost] = Field(default_factory=list, max_length=20)
    investments: list[Investment] = Field(default_factory=list, max_length=20)
    activities: list[NewActivity] = Field(default_factory=list, max_length=10)


def _month_add(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _month_end(d: date) -> date:
    return _month_add(d, 1) - timedelta(days=1)


def baseline(db, base_months: int, today: date | None = None) -> dict:
    today = today or local_today()
    this_month = date(today.year, today.month, 1)
    first = _month_add(this_month, -base_months)
    last = this_month - timedelta(days=1)
    tid = db.info.get("tenant_id")
    s = period_summary(db, tid, first, last)
    k = s["kpis"]
    sales_ht = k["gross_margin"] + k["cost_of_goods"]       # CA HT après remises
    months = base_months
    exp_by_cat = {c["category"]: c["amount"] / months for c in s["expenses_by_category"]}
    # Saisonnalité : CA par mois civil sur les 12 derniers mois complets
    year_first = _month_add(this_month, -12)
    seasonal = [1.0] * 12
    ys = period_summary(db, tid, year_first, last)
    by_month: dict = {}
    for d in ys["daily"]:
        by_month[d["date"][:7]] = by_month.get(d["date"][:7], 0) + d["revenue"]
    first_sale = next((d["date"] for d in ys["daily"] if d["revenue"] > 0), None)
    has_year = first_sale is not None and first_sale[:7] == year_first.isoformat()[:7] and len(by_month) >= 12
    if has_year:
        mean = sum(by_month.values()) / 12
        if mean > 0:
            for key, v in by_month.items():
                m = int(key[5:7]) - 1
                seasonal[m] = max(0.6, min(1.6, 1 + (v / mean - 1) * 0.5))
            norm = sum(seasonal) / 12
            seasonal = [x / norm for x in seasonal]
    return {
        "from": first.isoformat(), "to": last.isoformat(), "months": months,
        "sales_ht": sales_ht / months, "cogs": k["cost_of_goods"] / months,
        "expenses": sum(exp_by_cat.values()), "expenses_by_category": exp_by_cat,
        "seasonal": seasonal, "seasonal_used": has_year, "rate": s["rate"],
    }


def project(base: dict, p: ScenarioParams, start: date) -> dict:
    vol = (1 + p.volume_pct / 100) * (1 + p.elasticity * p.price_pct / 100)
    price = 1 + p.price_pct / 100
    cost_unit = (1 + p.cost_pct / 100) * (1 + p.usd_share_pct / 100 * p.fx_pct / 100)
    exp_mult = 1 + p.expense_pct / 100
    months = []
    cum_base = cum = 0.0
    payback = None
    invest_total = sum(i.amount for i in p.investments)
    for n in range(1, p.horizon + 1):
        d = _month_add(start, n - 1)
        season = base["seasonal"][d.month - 1]
        growth = (1 + p.growth_pct_year / 100) ** ((n - 1) / 12)
        b_sales = base["sales_ht"] * season
        b_cogs = base["cogs"] * season
        b_exp = base["expenses"]
        b_res = b_sales - b_cogs - b_exp
        sales = b_sales * vol * price * growth
        cogs = b_cogs * vol * cost_unit * growth
        exp = b_exp * exp_mult + sum(e.amount for e in p.extra_costs if n >= e.from_month)
        act_sales = act_margin = act_costs = 0.0
        for a in p.activities:
            if n < a.from_month:
                continue
            ramp = 1.0 if a.ramp_months == 0 else min(1.0, (n - a.from_month + 1) / a.ramp_months)
            rev = a.monthly_revenue * ramp * season
            act_sales += rev
            act_margin += rev * a.margin_pct / 100
            act_costs += a.monthly_costs
        sales += act_sales
        cogs += act_sales - act_margin
        exp += act_costs
        invest = sum(i.amount for i in p.investments if i.month == n)
        res = sales - cogs - exp
        cum_base += b_res
        cum += res - invest
        if invest_total and payback is None and n >= max(i.month for i in p.investments) and cum - cum_base >= 0:
            payback = n
        months.append({
            "month": d.isoformat()[:7], "label": f"{(MONTHS_EN if get_lang() == 'en' else MONTHS_FR)[d.month - 1]} {d.year}",
            "base_sales": round(b_sales, 2), "base_result": round(b_res, 2),
            "sales": round(sales, 2), "gross_margin": round(sales - cogs, 2), "expenses": round(exp, 2),
            "investment": round(invest, 2), "result": round(res, 2),
            "cum_base": round(cum_base, 2), "cum": round(cum, 2),
        })
    tot = {
        "base_sales": round(sum(m["base_sales"] for m in months), 2),
        "base_result": round(sum(m["base_result"] for m in months), 2),
        "sales": round(sum(m["sales"] for m in months), 2),
        "gross_margin": round(sum(m["gross_margin"] for m in months), 2),
        "expenses": round(sum(m["expenses"] for m in months), 2),
        "investments": round(invest_total, 2),
        "result": round(sum(m["result"] for m in months), 2),
        "cash": round(cum, 2),
    }
    tot["delta_result"] = round(tot["cash"] - tot["base_result"], 2)
    tot["gross_margin_pct"] = round(tot["gross_margin"] / tot["sales"] * 100, 1) if tot["sales"] else None
    tot["break_even_sales_month"] = None
    gm_rate = tot["gross_margin"] / tot["sales"] if tot["sales"] else 0
    if gm_rate > 0:
        tot["break_even_sales_month"] = round(tot["expenses"] / p.horizon / gm_rate, 2)
    return {"months": months, "totals": tot, "payback_month": payback}


SENSITIVITY = [("price_pct", "Prix de vente"), ("volume_pct", "Volume vendu"), ("cost_pct", "Coût d'achat"),
               ("expense_pct", "Charges"), ("fx_pct", "Taux HTG/USD")]


def sensitivity(base: dict, p: ScenarioParams, start: date) -> list[dict]:
    """Effet sur le cumul de trésorerie d'une variation de ±10 points de chaque levier (le reste inchangé)."""
    ref = project(base, p, start)["totals"]["cash"]
    out = []
    for field, label in SENSITIVITY:
        if field == "fx_pct" and p.usd_share_pct == 0:
            continue
        lo = project(base, p.model_copy(update={field: getattr(p, field) - 10}), start)["totals"]["cash"]
        hi = project(base, p.model_copy(update={field: getattr(p, field) + 10}), start)["totals"]["cash"]
        out.append({"lever": field, "label": label, "minus": round(lo - ref, 2), "plus": round(hi - ref, 2)})
    out.sort(key=lambda r: -max(abs(r["minus"]), abs(r["plus"])))
    return out


def run(db, p: ScenarioParams, today: date | None = None) -> dict:
    today = today or local_today()
    base = baseline(db, p.base_months, today)
    start = date(today.year, today.month, 1)
    res = project(base, p, start)
    return {"baseline": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in base.items()
                         if k not in ("expenses_by_category", "seasonal")}
            | {"expenses_by_category": {k: round(v, 2) for k, v in base["expenses_by_category"].items()},
               "seasonal": [round(x, 3) for x in base["seasonal"]]},
            "params": p.model_dump(), **res, "sensitivity": sensitivity(base, p, start)}
