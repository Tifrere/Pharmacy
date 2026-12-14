import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class ExchangeRate(Base, TimestampMixin):
    """Taux du jour HTG / USD saisi par la pharmacie (un taux par jour et par tenant).

    Les montants sont stockés en gourdes (HTG). Le taux sert uniquement à
    l'affichage en dollars : on ne convertit jamais les montants stockés.
    """
    __tablename__ = "exchange_rates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rate_date", name="uq_exchange_rates_tenant_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rate_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Nombre de gourdes pour 1 dollar US
    htg_per_usd: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)
    # Ex. "BRH" (taux de référence), "banque", "manuel"
    source: Mapped[str] = mapped_column(String(64), default="manuel", nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
