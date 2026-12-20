"""Caisse hors ligne (synchronisation) et paiements MonCash / NatCash.

Revision ID: 0019_offline_mobile_money
Revises: 0018_planning
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0019_offline_mobile_money"
down_revision = "0018_planning"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB


def upgrade() -> None:
    op.create_table(
        "mobile_payments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("provider", sa.String(16), nullable=False),          # moncash | natcash
        sa.Column("mode", sa.String(8), nullable=False),               # demo | sandbox | live
        sa.Column("order_id", sa.String(64), nullable=False, unique=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("payment_url", sa.String(500), nullable=True),
        sa.Column("transaction_id", sa.String(64), nullable=True),
        sa.Column("payer", sa.String(32), nullable=True),
        sa.Column("message", sa.String(300), nullable=True),
        sa.Column("cash_session_id", UUID, nullable=True, index=True),
        sa.Column("sale_id", UUID, nullable=True, index=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.execute("ALTER TABLE mobile_payments ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_isolation_mobile_payments ON mobile_payments
        USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
        WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
    """)
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON mobile_payments TO neurynex_app")

    op.add_column("pos_payments", sa.Column("provider", sa.String(16), nullable=True))
    op.add_column("pos_payments", sa.Column("mobile_payment_id", UUID, nullable=True))
    op.add_column("pos_sales", sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pos_sales", sa.Column("sync_warnings", JSONB, nullable=False,
                                         server_default=sa.text("'[]'::jsonb")))
    # Une vente hors ligne n'est enregistrée qu'une fois, même si la caisse la renvoie plusieurs fois
    op.create_index("uq_pos_sales_tenant_sync_id", "pos_sales", ["tenant_id", "sync_id"], unique=True,
                    postgresql_where=sa.text("sync_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_pos_sales_tenant_sync_id", table_name="pos_sales")
    op.drop_column("pos_sales", "sync_warnings")
    op.drop_column("pos_sales", "synced_at")
    op.drop_column("pos_payments", "mobile_payment_id")
    op.drop_column("pos_payments", "provider")
    op.execute("DROP POLICY IF EXISTS tenant_isolation_mobile_payments ON mobile_payments")
    op.drop_table("mobile_payments")
