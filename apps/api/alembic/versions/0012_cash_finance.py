"""Caisse & Finance : sessions de caisse, mouvements d'espèces, dépenses.

Revision ID: 0012_cash_finance
Revises: 0011_default_supplier
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0012_cash_finance"
down_revision = "0011_default_supplier"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TABLES = ("cash_sessions", "cash_movements", "expenses")


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "cash_sessions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("register_id", UUID, sa.ForeignKey("cash_registers.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("warehouse_id", UUID, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("opened_by", UUID, nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("opening_float", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("closed_by", UUID, nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expected_cash", sa.Numeric(14, 2), nullable=True),
        sa.Column("counted_cash", sa.Numeric(14, 2), nullable=True),
        sa.Column("difference", sa.Numeric(14, 2), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        *_ts(),
    )
    op.create_index("uq_cash_sessions_one_open", "cash_sessions", ["register_id"], unique=True,
                    postgresql_where=sa.text("status = 'open'"))

    op.create_table(
        "cash_movements",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("session_id", UUID, sa.ForeignKey("cash_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("expense_id", UUID, nullable=True),
        sa.Column("created_by", UUID, nullable=True),
        *_ts(),
    )

    op.create_table(
        "expenses",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("expense_date", sa.Date, nullable=False, index=True),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("payment_method", sa.String(16), nullable=False),
        sa.Column("supplier_id", UUID, nullable=True),
        sa.Column("cash_session_id", UUID, nullable=True),
        sa.Column("reference", sa.String(128), nullable=True),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
    )

    op.add_column("pos_sales", sa.Column("cash_session_id", UUID, nullable=True))
    op.create_index("ix_pos_sales_cash_session_id", "pos_sales", ["cash_session_id"])

    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{t} ON {t}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO neurynex_app")


def downgrade() -> None:
    op.drop_index("ix_pos_sales_cash_session_id", table_name="pos_sales")
    op.drop_column("pos_sales", "cash_session_id")
    for t in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{t} ON {t}")
        op.drop_table(t)
