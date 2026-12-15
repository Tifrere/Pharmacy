"""WhatsApp AI : canal (numéro WhatsApp Business), conversations, messages, demandes à valider.

L'assistant répond aux clients (disponibilité, prix, horaires) et enregistre des demandes
(réservation, renouvellement, rappel) qu'un membre de l'équipe valide. Il ne délivre rien,
ne modifie aucune ordonnance et ne propose aucune substitution : ces sujets passent
à un pharmacien.
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

PROVIDERS = ("demo", "meta", "twilio")
AI_MODES = ("auto", "draft", "off")      # auto : l'IA répond ; draft : l'équipe valide chaque réponse


class WhatsappChannel(Base, TimestampMixin):
    __tablename__ = "whatsapp_channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(16), default="demo", nullable=False)
    # Identifiant du numéro chez le fournisseur (Meta : phone_number_id ; Twilio : numéro « whatsapp:+509… »)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    display_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_mode: Mapped[str] = mapped_column(String(8), default="auto", nullable=False)
    pharmacy_info: Mapped[str | None] = mapped_column(Text, nullable=True)   # adresse, horaires, livraison…
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class WhatsappConversation(Base, TimestampMixin):
    __tablename__ = "whatsapp_conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    wa_phone: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    contact_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # ai : l'assistant répond ; human : un membre de l'équipe a la main ; closed
    status: Mapped[str] = mapped_column(String(8), default="ai", nullable=False)
    handoff_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    unread: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class WhatsappMessage(Base):
    __tablename__ = "whatsapp_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)        # in | out
    author: Mapped[str] = mapped_column(String(8), nullable=False)           # customer | ai | staff | system
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # received | draft | sent | failed | rejected
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    ai_meta: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Heure réelle (pas celle du début de transaction) : un message et sa réponse restent dans l'ordre
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC),
                                                 server_default=func.now(), nullable=False)


class WhatsappRequest(Base, TimestampMixin):
    """Demande d'un client enregistrée par l'assistant, à valider par l'équipe."""
    __tablename__ = "whatsapp_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)    # reservation | renewal | callback
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)  # pending|approved|rejected
    items: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    needs_prescription: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
