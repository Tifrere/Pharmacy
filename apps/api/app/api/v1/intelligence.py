"""Pilotage IA : optimisation des stocks, intelligence multisite, rentabilité par pharmacie, simulation
financière et modèles de prévision personnalisés. Tout est suggestion : rien ne bouge sans l'équipe."""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.batch import Batch
from app.models.planning import FinanceScenario, ForecastOverride, ForecastSettings, StockPolicy
from app.models.transfer import Transfer, TransferLine
from app.models.user import User
from app.models.warehouse import Warehouse
from app.services import pricing_service as ps
from app.services.ai import forecast as F
from app.services.ai import multisite, optimization, profitability, simulation
from app.services.ai.insights import MODELS

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


# ---------------------------------------------------------------- optimisation des stocks

@router.get("/stock-optimization")
def stock_optimization(db: Session = Depends(tenant_db), _: User = Depends(require_permission("ai.read"))):
    return optimization.compute(db)


class PolicyKey(BaseModel):
    warehouse_id: uuid.UUID
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID


class ApplyIn(BaseModel):
    items: list[PolicyKey] | None = Field(None, max_length=5000)


@router.post("/stock-optimization/apply")
def apply_policies(payload: ApplyIn, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("stock.write"))):
    data = optimization.compute(db)
    keys = {(k.warehouse_id, k.item_type, k.item_id) for k in payload.items} if payload.items is not None else None
    n = optimization.apply_policies(db, user.id, data["rows"], keys)
    log_action(db, user, "stock_policy.apply", "stock_policy", "-", {"count": n})
    return {"applied": n}


class PolicyIn(PolicyKey):
    min_qty: float = Field(ge=0, le=1e7)
    max_qty: float = Field(ge=0, le=1e7)

    @model_validator(mode="after")
    def _order(self):
        if self.max_qty < self.min_qty:
            raise ValueError("Le max doit être supérieur ou égal au min")
        return self


@router.put("/stock-policies")
def set_policy(payload: PolicyIn, db: Session = Depends(tenant_db),
               user: User = Depends(require_permission("stock.write"))):
    if not db.get(Warehouse, payload.warehouse_id) or not db.get(MODELS[payload.item_type], payload.item_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Site ou article introuvable")
    p = db.scalar(select(StockPolicy).where(StockPolicy.warehouse_id == payload.warehouse_id,
                                            StockPolicy.item_type == payload.item_type,
                                            StockPolicy.item_id == payload.item_id))
    if p is None:
        p = StockPolicy(warehouse_id=payload.warehouse_id, item_type=payload.item_type, item_id=payload.item_id,
                        min_qty=0, max_qty=0)
        db.add(p)
    p.min_qty, p.max_qty, p.source, p.updated_by = payload.min_qty, payload.max_qty, "manual", user.id
    db.flush()
    log_action(db, user, "stock_policy.set", "stock_policy", str(p.id), payload.model_dump(mode="json"))
    return {"id": str(p.id), "min_qty": p.min_qty, "max_qty": p.max_qty, "source": p.source}


@router.delete("/stock-policies/{warehouse_id}/{item_type}/{item_id}", status_code=204)
def delete_policy(warehouse_id: uuid.UUID, item_type: str, item_id: uuid.UUID, db: Session = Depends(tenant_db),
                  user: User = Depends(require_permission("stock.write"))):
    p = db.scalar(select(StockPolicy).where(StockPolicy.warehouse_id == warehouse_id,
                                            StockPolicy.item_type == item_type, StockPolicy.item_id == item_id))
    if p:
        db.delete(p)
        log_action(db, user, "stock_policy.delete", "stock_policy", str(p.id), {})


# ---------------------------------------------------------------- multisite

@router.get("/multisite")
def multisite_view(db: Session = Depends(tenant_db), _: User = Depends(require_permission("ai.read"))):
    data = optimization.compute(db)
    recos = multisite.recommendations(db, data)
    return {"sites": multisite.site_comparison(db, data), "recommendations": recos,
            "totals": {"count": len(recos), "value": round(sum(r["value"] for r in recos), 2),
                       "ruptures_avoided": len({(r["to_warehouse_id"], r["item_id"]) for r in recos
                                                if r["kind"] == "equilibrage" and r["priority"] == 0}),
                       "expiry_value": round(sum(r["value"] for r in recos if r["kind"] == "peremption"), 2)}}


class TransferLineIn(BaseModel):
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float = Field(gt=0, le=1e6)


class TransfersIn(BaseModel):
    lines: list[TransferLineIn] = Field(min_length=1, max_length=500)


@router.post("/multisite/transfers", status_code=201)
def create_transfers(payload: TransfersIn, db: Session = Depends(tenant_db),
                     user: User = Depends(require_permission("transfers.write"))):
    """Crée un transfert en brouillon par couple (source, destination). Le site source l'expédie ensuite."""
    groups: dict = {}
    for ln in payload.lines:
        if ln.from_warehouse_id == ln.to_warehouse_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Source et destination identiques")
        b = db.get(Batch, ln.batch_id)
        if not b or b.item_type != ln.item_type or b.item_id != ln.item_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Lot introuvable pour cet article")
        groups.setdefault((ln.from_warehouse_id, ln.to_warehouse_id), []).append(ln)
    for wid in {w for k in groups for w in k}:
        if not db.get(Warehouse, wid):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Site introuvable")
    out = []
    for (frm, to), lines in groups.items():
        t = Transfer(type="inter_facility", from_warehouse_id=frm, to_warehouse_id=to, status="draft",
                     requested_by=user.id, notes="Proposé par l'intelligence multisite")
        db.add(t)
        db.flush()
        for ln in lines:
            db.add(TransferLine(transfer_id=t.id, item_type=ln.item_type, item_id=ln.item_id, batch_id=ln.batch_id,
                                quantity=ln.quantity))
        out.append({"id": str(t.id), "from_warehouse_id": str(frm), "to_warehouse_id": str(to), "lines": len(lines)})
        log_action(db, user, "transfers.create", "transfer", str(t.id), {"source": "multisite", "lines": len(lines)})
    db.flush()
    return {"transfers": out}


# ---------------------------------------------------------------- rentabilité

@router.get("/profitability")
def profitability_view(
    date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
    allocation: str = Query("revenue", pattern="^(revenue|equal)$"),
    db: Session = Depends(tenant_db), _: User = Depends(require_permission("finance.read")),
):
    today = ps.local_today()
    last = date_to or today
    first = date_from or last.replace(day=1)
    if (last - first).days > 731:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Période limitée à deux ans")
    return profitability.compute(db, first, last, allocation)


@router.get("/profitability/trend")
def profitability_trend(months: int = Query(6, ge=2, le=24), db: Session = Depends(tenant_db),
                        _: User = Depends(require_permission("finance.read"))):
    return profitability.monthly_trend(db, months, ps.local_today())


# ---------------------------------------------------------------- simulation financière

@router.post("/simulation/run")
def simulation_run(payload: simulation.ScenarioParams, db: Session = Depends(tenant_db),
                   _: User = Depends(require_permission("finance.read"))):
    return simulation.run(db, payload)


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    params: simulation.ScenarioParams


def _sc_out(s: FinanceScenario) -> dict:
    return {"id": str(s.id), "name": s.name, "params": s.params, "updated_at": s.updated_at.isoformat()}


@router.get("/simulation/scenarios")
def list_scenarios(db: Session = Depends(tenant_db), _: User = Depends(require_permission("finance.read"))):
    return [_sc_out(s) for s in db.scalars(select(FinanceScenario).order_by(FinanceScenario.updated_at.desc()))]


@router.post("/simulation/scenarios", status_code=201)
def save_scenario(payload: ScenarioIn, db: Session = Depends(tenant_db),
                  user: User = Depends(require_permission("finance.read"))):
    s = db.scalar(select(FinanceScenario).where(FinanceScenario.name == payload.name))
    if s is None:
        s = FinanceScenario(name=payload.name, created_by=user.id)
        db.add(s)
    s.params = payload.params.model_dump()
    db.flush()
    db.refresh(s)
    log_action(db, user, "simulation.save", "finance_scenario", str(s.id), {"name": s.name})
    return _sc_out(s)


@router.delete("/simulation/scenarios/{scenario_id}", status_code=204)
def delete_scenario(scenario_id: uuid.UUID, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("finance.read"))):
    s = db.get(FinanceScenario, scenario_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scénario introuvable")
    db.delete(s)
    log_action(db, user, "simulation.delete", "finance_scenario", str(scenario_id), {"name": s.name})


# ---------------------------------------------------------------- modèles IA personnalisés

class ExcludedPeriod(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    from_: date = Field(alias="from")
    to: date

    @model_validator(mode="after")
    def _order(self):
        if self.to < self.from_:
            raise ValueError("La fin de la période précède son début")
        return self


class ModelSettingsIn(BaseModel):
    profile: str = Field("standard", pattern="^(standard|reactif|stable)$")
    service_level: float = Field(0.95)
    review_days: int = Field(14, ge=1, le=90)
    use_weekday: bool = True
    use_annual: bool = True
    intermittent_threshold: float = Field(0.6, ge=0.3, le=0.9)
    holding_rate: float = Field(0.2, ge=0, le=1)
    excluded_periods: list[ExcludedPeriod] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _level(self):
        if round(self.service_level, 2) not in F.SERVICE_Z:
            raise ValueError("Taux de service possible : 90, 95, 98 ou 99 %")
        return self

    def as_row(self) -> dict:
        d = self.model_dump(exclude={"excluded_periods"})
        d["excluded_periods"] = [{"label": e.label, "from": e.from_.isoformat(), "to": e.to.isoformat()}
                                 for e in self.excluded_periods]
        return d


def _settings_row(db: Session, tenant_id) -> ForecastSettings | None:
    return db.scalar(select(ForecastSettings).where(ForecastSettings.tenant_id == tenant_id))


def _settings_out(st: ForecastSettings | None) -> dict:
    if st is None:
        return ModelSettingsIn().as_row() | {"customized": False}
    return {"profile": st.profile, "service_level": st.service_level, "review_days": st.review_days,
            "use_weekday": st.use_weekday, "use_annual": st.use_annual,
            "intermittent_threshold": st.intermittent_threshold, "holding_rate": st.holding_rate,
            "excluded_periods": st.excluded_periods, "customized": True}


class _Tmp:
    def __init__(self, d: dict):
        self.__dict__.update(d)


@router.get("/models")
def models_view(db: Session = Depends(tenant_db), user: User = Depends(require_permission("ai.read"))):
    ovs = db.scalars(select(ForecastOverride).order_by(ForecastOverride.updated_at.desc())).all()
    names = {}
    for t, model in MODELS.items():
        ids = [o.item_id for o in ovs if o.item_type == t]
        if ids:
            names.update({(t, i): n for i, n in db.execute(select(model.id, model.name).where(model.id.in_(ids)))})
    return {
        "settings": _settings_out(_settings_row(db, user.tenant_id)),
        "profiles": [{"code": "standard", "label": "Standard", "help": "Équilibre entre réactivité et stabilité."},
                     {"code": "reactif", "label": "Réactif", "help": "Suit vite les changements : nouveaux produits,"
                      " marché qui bouge. Plus sensible aux ventes exceptionnelles."},
                     {"code": "stable", "label": "Stable", "help": "Lisse fortement : produits de fond, ventes "
                      "irrégulières. Réagit lentement aux vraies hausses."}],
        "overrides": [{"item_type": o.item_type, "item_id": str(o.item_id), "name": names.get((o.item_type, o.item_id), "?"),
                       "method": o.method, "manual_daily": o.manual_daily, "multiplier": o.multiplier,
                       "mult_from": o.mult_from.isoformat() if o.mult_from else None,
                       "mult_to": o.mult_to.isoformat() if o.mult_to else None, "note": o.note,
                       "updated_at": o.updated_at.isoformat()} for o in ovs],
    }


@router.post("/models/evaluate")
def models_evaluate(payload: ModelSettingsIn, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("ai.read"))):
    """Compare le modèle actuel et les réglages proposés sur les 4 dernières semaines (sans rien enregistrer)."""
    current = F.config_from(_settings_row(db, user.tenant_id))
    proposed = F.config_from(_Tmp(payload.as_row()))
    return {"current": F.evaluate_config(db, current), "proposed": F.evaluate_config(db, proposed),
            "standard": F.evaluate_config(db, F.DEFAULT)}


@router.put("/models/settings")
def models_save(payload: ModelSettingsIn, db: Session = Depends(tenant_db),
                user: User = Depends(require_permission("ai.write"))):
    st = _settings_row(db, user.tenant_id)
    if st is None:
        st = ForecastSettings(tenant_id=user.tenant_id)
        db.add(st)
    for k, v in payload.as_row().items():
        setattr(st, k, v)
    st.updated_by = user.id
    db.flush()
    log_action(db, user, "forecast_model.settings", "forecast_settings", str(st.id), payload.as_row())
    return _settings_out(st)


class OverrideIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    method: str = Field("auto", pattern="^(auto|moyenne|manuel)$")
    manual_daily: float | None = Field(None, ge=0, le=1e6)
    multiplier: float | None = Field(None, gt=0, le=20)
    mult_from: date | None = None
    mult_to: date | None = None
    note: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _check(self):
        if self.method == "manuel" and self.manual_daily is None:
            raise ValueError("Indiquez le débit journalier manuel")
        if self.mult_from and self.mult_to and self.mult_to < self.mult_from:
            raise ValueError("La fin du coefficient précède son début")
        if (self.mult_from or self.mult_to) and not self.multiplier:
            raise ValueError("Indiquez le coefficient")
        return self


@router.put("/models/overrides")
def set_override(payload: OverrideIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("ai.write"))):
    if not db.get(MODELS[payload.item_type], payload.item_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    o = db.scalar(select(ForecastOverride).where(ForecastOverride.item_type == payload.item_type,
                                                 ForecastOverride.item_id == payload.item_id))
    if o is None:
        o = ForecastOverride(item_type=payload.item_type, item_id=payload.item_id)
        db.add(o)
    for k, v in payload.model_dump(exclude={"item_type", "item_id"}).items():
        setattr(o, k, v)
    o.updated_by = user.id
    db.flush()
    log_action(db, user, "forecast_model.override", "forecast_override", str(o.id), payload.model_dump(mode="json"))
    return {"ok": True}


@router.delete("/models/overrides/{item_type}/{item_id}", status_code=204)
def delete_override(item_type: str, item_id: uuid.UUID, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("ai.write"))):
    o = db.scalar(select(ForecastOverride).where(ForecastOverride.item_type == item_type,
                                                 ForecastOverride.item_id == item_id))
    if o:
        db.delete(o)
        log_action(db, user, "forecast_model.override_delete", "forecast_override", str(o.id), {})



