"""dashboard: exchange_rates (taux du jour HTG/USD) + index de lecture du tableau de bord

Revision ID: 0009_dashboard
Revises: 0008_sales_dispensing
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0009_dashboard"
down_revision = "0008_sales_dispensing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exchange_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("htg_per_usd", sa.Numeric(12, 4), nullable=False),
        sa.Column("source", sa.String(64), nullable=False, server_default="manuel"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "rate_date", name="uq_exchange_rates_tenant_date"),
        sa.CheckConstraint("htg_per_usd > 0", name="ck_exchange_rates_positive"),
    )
    op.create_index("ix_exchange_rates_tenant_id", "exchange_rates", ["tenant_id"])

    op.execute("ALTER TABLE exchange_rates ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation_exchange_rates ON exchange_rates
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
        WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """
    )
    op.execute("GRANT ALL ON exchange_rates TO neurynex_service")

    # Index utilisés par les agrégats journaliers du tableau de bord
    op.create_index("ix_pos_sales_tenant_sold_at", "pos_sales", ["tenant_id", "sold_at"])
    op.create_index("ix_dispensings_tenant_dispensed_at", "dispensings", ["tenant_id", "dispensed_at"])
    op.create_index("ix_controlled_register_tenant_performed_at", "controlled_register", ["tenant_id", "performed_at"])


def downgrade() -> None:
    op.drop_index("ix_controlled_register_tenant_performed_at", table_name="controlled_register")
    op.drop_index("ix_dispensings_tenant_dispensed_at", table_name="dispensings")
    op.drop_index("ix_pos_sales_tenant_sold_at", table_name="pos_sales")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_exchange_rates ON exchange_rates")
    op.drop_index("ix_exchange_rates_tenant_id", table_name="exchange_rates")
    op.drop_table("exchange_rates")
