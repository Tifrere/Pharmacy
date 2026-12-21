"""stock_reservations table + RLS

Revision ID: 0007_reservations
Revises: 0006_barcode_and_reports
Create Date: 2025-01-07
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0007_reservations"
down_revision = "0006_barcode_and_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stock_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stock_item_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("stock_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("warehouse_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("location_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_type", sa.String(16), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("reference_type", sa.String(32), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("reserved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reserved_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_stock_reservations_tenant_id", "stock_reservations", ["tenant_id"])
    op.create_index("ix_stock_reservations_stock_item_id", "stock_reservations", ["stock_item_id"])
    op.create_index("ix_stock_reservations_tenant_status",
                    "stock_reservations", ["tenant_id", "status"])
    op.create_index("ix_stock_reservations_tenant_ref",
                    "stock_reservations", ["tenant_id", "reference_type", "reference_id"])
    op.create_check_constraint("ck_stock_reservations_qty_pos",
                               "stock_reservations", "quantity > 0")

    op.execute("ALTER TABLE stock_reservations ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation_stock_reservations ON stock_reservations
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
        WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
    """)
    op.execute("GRANT ALL ON stock_reservations TO neurynex_service")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation_stock_reservations ON stock_reservations")
    op.drop_table("stock_reservations")
