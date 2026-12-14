import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.audit import AuditLog
from app.models.user import User
from app.schemas.dashboard import DashboardOverview, ExchangeRateIn, ExchangeRateOut
from app.services import dashboard_service as svc

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

ALLOWED_DAYS = (7, 30, 90)


@router.get("/overview", response_model=DashboardOverview, response_model_by_alias=True)
def overview(
    days: int = Query(30, description="Période d'analyse en jours : 7, 30 ou 90"),
    warehouse_id: uuid.UUID | None = Query(None, description="Officine ou dépôt ; vide = tout le réseau"),
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("dashboard.read")),
):
    """Toutes les données du tableau de bord en un appel (montants en HTG)."""
    if days not in ALLOWED_DAYS:
        raise HTTPException(422, "days doit valoir 7, 30 ou 90")
    return svc.build_overview(db, user.tenant_id, days=days, warehouse_id=warehouse_id)


@router.get("/kpis")
def kpis(
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("dashboard.read")),
):
    """Format historique (Phase 0-2), conservé pour compatibilité."""
    return svc.build_kpis(db, user.tenant_id)


@router.get("/exchange-rate", response_model=ExchangeRateOut)
def get_exchange_rate(
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("dashboard.read")),
):
    return svc.current_rate(db, user.tenant_id)


@router.put("/exchange-rate", response_model=ExchangeRateOut)
def put_exchange_rate(
    payload: ExchangeRateIn,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("exchange_rates.write")),
):
    """Saisit le taux du jour (1 USD = N HTG). Un seul taux par jour : la saisie remplace."""
    rate_date = payload.rate_date or svc.local_now().date()
    row = svc.set_rate(db, user.tenant_id, rate_date, payload.htg_per_usd, payload.source, user.id)
    db.add(AuditLog(
        tenant_id=user.tenant_id, user_id=user.id, action="exchange_rate.set",
        entity="exchange_rate", entity_id=str(row.id),
        payload={"rate_date": rate_date.isoformat(), "htg_per_usd": payload.htg_per_usd, "source": payload.source},
    ))
    db.flush()
    return svc.current_rate(db, user.tenant_id, rate_date)
