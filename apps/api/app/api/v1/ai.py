"""Pharmacy AI : analyses (réapprovisionnement, péremption, anomalies) et copilote de gestion."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.config import settings
from app.core.deps import require_permission, tenant_db
from app.models.tenant import Tenant
from app.models.user import User
from app.services.ai import copilot, insights

router = APIRouter(prefix="/ai", tags=["pharmacy-ai"])


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class CopilotIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)


class OrderLine(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: str
    quantity: float = Field(gt=0, le=100000)
    supplier_id: str | None = None


class DraftOrdersIn(BaseModel):
    lines: list[OrderLine] = Field(min_length=1, max_length=200)


@router.get("/status")
def ai_status(_: User = Depends(require_permission("ai.read"))):
    return {"engine": "claude" if settings.ANTHROPIC_API_KEY else "demo",
            "model": settings.AI_MODEL if settings.ANTHROPIC_API_KEY else None}


@router.get("/insights")
def get_insights(db: Session = Depends(tenant_db), _: User = Depends(require_permission("ai.read"))):
    return insights.summary(db)


@router.post("/reorder/draft-orders", status_code=201)
def draft_orders(payload: DraftOrdersIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("procurement.write"))):
    orders, skipped = insights.create_draft_orders(db, [ln.model_dump() for ln in payload.lines], user.id)
    if not orders:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Aucun bon créé : renseignez un fournisseur habituel pour ces articles"
                            + (f" ({', '.join(skipped)})" if skipped else ""))
    log_action(db, user, "ai.reorder.draft_orders", "purchase_order", ",".join(str(o.id) for o in orders),
               {"lines": len(payload.lines), "skipped": skipped})
    return {"orders": [{"id": str(o.id), "order_number": o.order_number, "total": float(o.total_amount)} for o in orders],
            "skipped": skipped}


@router.post("/copilot")
def ask(payload: CopilotIn, db: Session = Depends(tenant_db), user: User = Depends(require_permission("ai.read"))):
    if payload.messages[-1].role != "user":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Le dernier message doit venir de l'utilisateur")
    t = db.get(Tenant, user.tenant_id)
    res = copilot.answer(db, user.tenant_id, t.name if t else "la pharmacie", [m.model_dump() for m in payload.messages])
    log_action(db, user, "ai.copilot.ask", "copilot", None,
               {"question": payload.messages[-1].content[:300], "engine": res.engine, "tools": res.tools})
    return {"reply": res.reply, "engine": res.engine, "model": res.model, "tools": res.tools}


# ---------------------------------------------------------------- prévision de la demande

METHOD_LABEL = {"tendance_hebdo": "Tendance + profil hebdomadaire", "saisonnier": "Tendance + saison annuelle",
                "intermittent": "Ventes rares (Croston)", "aucune_vente": "Aucune vente",
                "manuel": "Débit fixé à la main", "moyenne": "Moyenne des 8 semaines"}


def _item_names(db: Session, keys) -> dict:
    from sqlalchemy import select
    out = {}
    for t, model in insights.MODELS.items():
        ids = [i for tt, i in keys if tt == t]
        if ids:
            for it in db.scalars(select(model).where(model.id.in_(ids))):
                out[(t, it.id)] = it
    return out


def _fc_row(key, it, fc, stock: float) -> dict:
    t, i = key
    avg = fc["avg_daily"]
    return {"item_type": t, "item_id": str(i), "name": it.name if it else "?",
            "method": fc["method"], "method_label": METHOD_LABEL.get(fc["method"], fc["method"]),
            "override": fc.get("override"),
            "avg_daily": round(avg, 2), "next_7": round(sum(fc["daily"][:7]), 1),
            "next_28": round(fc["total"], 1), "trend_pct": fc["trend_pct"],
            "annual_factor": round(fc["annual"], 2), "history_days": fc["history_days"],
            "wape": None if fc["wape"] is None else round(fc["wape"], 3),
            "naive_wape": None if fc["naive_wape"] is None else round(fc["naive_wape"], 3),
            "reliability": fc["reliability"], "stock": round(stock, 1),
            "cover_days": round(stock / avg, 1) if avg > 0 else None}


@router.get("/forecast")
def forecast_list(db: Session = Depends(tenant_db), _: User = Depends(require_permission("ai.read"))):
    """Prévision à 28 jours de chaque article vendu (15 derniers mois), avec la fiabilité mesurée par
    backtest sur les 4 dernières semaines (erreur WAPE, comparée à la moyenne simple des 8 semaines)."""
    from app.services.ai import forecast as F
    fcs = F.forecast_all(db, with_backtest=True)
    names = _item_names(db, fcs.keys())
    stock = insights._stock(db)
    rows = [_fc_row(k, names.get(k), fc, stock.get(k, 0.0)) for k, fc in fcs.items()
            if k in names and getattr(names[k], "deleted_at", None) is None]
    rows.sort(key=lambda r: -r["next_28"])
    measured = [r for r in rows if r["wape"] is not None and r["naive_wape"] is not None]
    return {"horizon_days": F.HORIZON, "items": rows,
            "summary": {"items": len(rows), "measured": len(measured),
                        "better_than_naive": sum(1 for r in measured if r["wape"] <= r["naive_wape"]),
                        "by_reliability": {k: sum(1 for r in rows if r["reliability"] == k)
                                           for k in ("bonne", "moyenne", "faible", "non mesurable",
                                                     "données insuffisantes")}}}


@router.get("/forecast/{item_type}/{item_id}")
def forecast_detail(item_type: str, item_id: str, db: Session = Depends(tenant_db),
                    _: User = Depends(require_permission("ai.read"))):
    """Historique des 90 derniers jours + prévision à 28 jours avec intervalle à 80 %."""
    import uuid as _uuid
    from datetime import timedelta

    from app.services import pricing_service as ps
    from app.services.ai import forecast as F
    if item_type not in insights.MODELS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Type d'article inconnu")
    try:
        iid = _uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    it = db.get(insights.MODELS[item_type], iid)
    if not it:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    key = (item_type, iid)
    today = ps.local_today()
    fc = F.forecast_all(db, with_backtest=True, keys={key}).get(key)
    hist = F.daily_history(db, today, days=F.HISTORY_DAYS, keys={key}).get(key, {})
    stock = insights._stock(db).get(key, 0.0)
    if fc is None:
        fc = F.item_forecast({}, today - timedelta(days=1))
        fc |= {"wape": None, "naive_wape": None}
    # Historique arrêté hier → la prévision couvre aujourd'hui et les jours suivants ; si l'article
    # n'a été vendu qu'aujourd'hui, forecast_all a utilisé aujourd'hui et la prévision commence demain.
    only_today = hist.get(today, 0) > 0 and not any(q > 0 for d, q in hist.items() if d < today)
    start = today + timedelta(days=1) if only_today else today
    end_hist = today - timedelta(days=1)
    history = [{"date": (end_hist - timedelta(days=89 - k)).isoformat(),
                "qty": hist.get(end_hist - timedelta(days=89 - k), 0.0)} for k in range(90)]
    forecast = [{"date": (start + timedelta(days=k)).isoformat(), "qty": round(fc["daily"][k], 2),
                 "lower": round(fc["lower"][k], 2), "upper": round(fc["upper"][k], 2)} for k in range(F.HORIZON)]
    days = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    return {"item": _fc_row(key, it, fc, stock), "history": history, "forecast": forecast,
            "today_qty": hist.get(today, 0.0),
            "dow_factors": [{"day": d, "factor": round(f, 2)} for d, f in zip(days, fc["dow"], strict=True)]}
