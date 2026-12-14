import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin


class Prescription(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "prescriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False, index=True
    )
    prescriber_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prescriber_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    issued_date: Mapped[date] = mapped_column(Date, nullable=False)
    # paper|scan|e_prescription|hospital
    source: Mapped[str] = mapped_column(String(32), default="paper", nullable=False)
    # received|validated|partially_dispensed|dispensed|rejected|expired
    status: Mapped[str] = mapped_column(String(32), default="received", nullable=False, index=True)
    document_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    validated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    lines = relationship("PrescriptionLine", back_populates="prescription", cascade="all, delete-orphan")


class PrescriptionLine(Base, TimestampMixin):
    __tablename__ = "prescription_lines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    prescription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("prescriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    medication_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("medications.id"), nullable=False
    )
    dosage: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity_prescribed: Mapped[float] = mapped_column(Numeric(14, 3), nullable=False)
    quantity_dispensed: Mapped[float] = mapped_column(Numeric(14, 3), default=0, nullable=False)
    substitution_allowed: Mapped[bool] = mapped_column(default=True, nullable=False)

    prescription = relationship("Prescription", back_populates="lines")
