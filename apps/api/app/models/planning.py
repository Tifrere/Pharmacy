"""Pilotage IA : réglages des modèles de prévision, seuils de stock par site, scénarios financiers."""
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _tenant(unique: bool = False):
    return mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
                         index=not unique, unique=unique)


class ForecastSettings(Base):
    """Modèle de prévision personnalisé d'une pharmacie (un par pharmacie)."""

    __tablename__ = "forecast_settings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = _tenant(unique=True)
    profile: Mapped[str] = mapped_column(String(16), default="standard", nullable=False)  # standard|reactif|stable
    service_level: Mapped[float] = mapped_column(Float, default=0.95, nullable=False)
    review_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    use_weekday: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    use_annual: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    intermittent_threshold: Mapped[float] = mapped_column(Float, default=0.6, nullable=False)
    holding_rate: Mapped[float] = mapped_column(Float, default=0.2, nullable=False)   # coût annuel de détention
    excluded_periods: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class ForecastOverride(Base):
    """Réglage d'un article : méthode imposée, débit manuel, coefficient temporaire (campagne, épidémie)."""

    __tablename__ = "forecast_overrides"
    __table_args__ = (UniqueConstraint("tenant_id", "item_type", "item_id", name="uq_forecast_override_item"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = _tenant()
    item_type: Mapped[str] = mapped_column(String(16), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    method: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)  # auto|moyenne|manuel
    manual_daily: Mapped[float | None] = mapped_column(Float, nullable=True)
    multiplier: Mapped[float | None] = mapped_column(Float, nullable=True)
    mult_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    mult_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class StockPolicy(Base):
    """Seuils appliqués d'un article dans un site : point de commande (min) et niveau cible (max)."""

    __tablename__ = "stock_policies"
    __table_args__ = (UniqueConstraint("tenant_id", "warehouse_id", "item_type", "item_id",
                                       name="uq_stock_policy_item"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = _tenant()
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id", ondelete="CASCADE"),
                                                    nullable=False, index=True)
    item_type: Mapped[str] = mapped_column(String(16), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    min_qty: Mapped[float] = mapped_column(Float, nullable=False)
    max_qty: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[str] = mapped_column(String(8), default="auto", nullable=False)  # auto|manual
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)


class FinanceScenario(Base):
    """Scénario de simulation financière enregistré (hypothèses seulement, recalculé à l'ouverture)."""

    __tablename__ = "finance_scenarios"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = _tenant()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now(), nullable=False)
