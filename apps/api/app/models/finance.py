"""Caisse & Finance : sessions de caisse, mouvements d'espèces, dépenses.

Montants stockés en HTG (devise de base), comme le reste de l'application.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, SoftDeleteMixin, TimestampMixin

# Catégories de départ de chaque pharmacie (code, libellé, nature par défaut, sous-catégories).
# Personnalisables ensuite : renommer, désactiver, ajouter catégories et sous-catégories.
DEFAULT_EXPENSE_CATEGORIES: list[tuple[str, str, str, list[str]]] = [
    ("personnel", "Personnel", "fixed", ["Salaires", "Primes", "Heures supplémentaires", "Charges sociales"]),
    ("location", "Location", "fixed", ["Loyer", "Location de dépôt"]),
    ("energie", "Énergie", "variable", ["Électricité", "Carburant", "Génératrice", "Batteries et onduleurs"]),
    ("telecom", "Télécommunications", "fixed", ["Internet", "Téléphone"]),
    ("transport", "Transport", "variable", ["Livraison", "Déplacements", "Distribution"]),
    ("maintenance", "Maintenance", "variable", ["Réfrigérateurs", "Climatiseurs", "Équipements"]),
    ("administration", "Administration", "variable", ["Fournitures", "Impression", "Papeterie"]),
    ("securite", "Sécurité", "fixed", ["Gardiennage", "Surveillance"]),
    ("marketing", "Marketing", "variable", ["Publicité", "Promotions"]),
    ("services_pro", "Services professionnels", "variable", ["Comptable", "Avocat", "Consultant"]),
    ("taxes", "Taxes et redevances", "variable", ["Impôts", "Licences", "Autorisations"]),
    ("services_financiers", "Services financiers", "variable", ["Frais bancaires", "Commissions", "Intérêts"]),
    ("assurances", "Assurances", "fixed", ["Locaux", "Marchandises", "Équipements"]),
    ("numerique", "Services numériques", "fixed", ["Logiciels", "Abonnements"]),
    ("autre", "Autres dépenses", "variable", ["Exceptionnelles", "Imprévues"]),
]
EXPENSE_CATEGORIES = tuple(c[0] for c in DEFAULT_EXPENSE_CATEGORIES)
# Statuts qui constatent une charge (date de la dépense) : ni brouillon, ni en attente, ni annulée
COUNTED_STATUSES = ("validated", "partial", "paid")


class CashSession(Base, TimestampMixin):
    """Une ouverture → clôture de caisse. Une seule session ouverte par caisse."""
    __tablename__ = "cash_sessions"
    __table_args__ = (
        Index("uq_cash_sessions_one_open", "register_id", unique=True,
              postgresql_where=text("status = 'open'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    register_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_registers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open|closed
    opened_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    opening_float: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expected_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    counted_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    difference: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)


class CashMovement(Base, TimestampMixin):
    """Entrée ou sortie d'espèces hors vente (dépôt en banque, appoint, petite dépense)."""
    __tablename__ = "cash_movements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cash_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(8), nullable=False)  # in|out
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    expense_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class Expense(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "expenses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False)   # code de la catégorie principale
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(16), nullable=False)  # cash|bank|mobile
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    cash_session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)   # n° de facture du bénéficiaire
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Gestion des dépenses (migration 0020). amount = montant en HTG.
    number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subcategory_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    payee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    currency: Mapped[str] = mapped_column(String(3), default="HTG", nullable=False)
    amount_currency: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    exchange_rate: Mapped[float] = mapped_column(Numeric(14, 4), default=1, nullable=False)
    nature: Mapped[str] = mapped_column(String(10), default="variable", nullable=False)   # fixed|variable
    status: Mapped[str] = mapped_column(String(12), default="validated", nullable=False)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, nullable=False)
    payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    funding_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    recurrence_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
