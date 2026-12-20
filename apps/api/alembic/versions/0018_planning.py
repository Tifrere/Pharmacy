"""Pilotage IA : modèles de prévision personnalisés, seuils de stock, scénarios financiers, charges par site.

Revision ID: 0018_planning
Revises: 0017_alerts
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0018_planning"
down_revision = "0017_alerts"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB
TABLES = ("forecast_settings", "forecast_overrides", "stock_policies", "finance_scenarios")


def _tenant(unique=False):
    return sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
                     index=not unique, unique=unique)


def _ts(name):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "forecast_settings",
        sa.Column("id", UUID, primary_key=True), _tenant(unique=True),
        sa.Column("profile", sa.String(16), nullable=False, server_default="standard"),
        sa.Column("service_level", sa.Float, nullable=False, server_default="0.95"),
        sa.Column("review_days", sa.Integer, nullable=False, server_default="14"),
        sa.Column("use_weekday", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("use_annual", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("intermittent_threshold", sa.Float, nullable=False, server_default="0.6"),
        sa.Column("holding_rate", sa.Float, nullable=False, server_default="0.2"),
        sa.Column("excluded_periods", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("updated_by", UUID, nullable=True), _ts("updated_at"),
    )
    op.create_table(
        "forecast_overrides",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("item_type", sa.String(16), nullable=False),
        sa.Column("item_id", UUID, nullable=False),
        sa.Column("method", sa.String(16), nullable=False, server_default="auto"),
        sa.Column("manual_daily", sa.Float, nullable=True),
        sa.Column("multiplier", sa.Float, nullable=True),
        sa.Column("mult_from", sa.Date, nullable=True),
        sa.Column("mult_to", sa.Date, nullable=True),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("updated_by", UUID, nullable=True), _ts("updated_at"),
        sa.UniqueConstraint("tenant_id", "item_type", "item_id", name="uq_forecast_override_item"),
    )
    op.create_table(
        "stock_policies",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("warehouse_id", UUID, sa.ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("item_type", sa.String(16), nullable=False),
        sa.Column("item_id", UUID, nullable=False),
        sa.Column("min_qty", sa.Float, nullable=False),
        sa.Column("max_qty", sa.Float, nullable=False),
        sa.Column("source", sa.String(8), nullable=False, server_default="auto"),
        sa.Column("updated_by", UUID, nullable=True), _ts("updated_at"),
        sa.UniqueConstraint("tenant_id", "warehouse_id", "item_type", "item_id", name="uq_stock_policy_item"),
    )
    op.create_table(
        "finance_scenarios",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("params", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_by", UUID, nullable=True), _ts("created_at"), _ts("updated_at"),
    )
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{t} ON {t}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO neurynex_app")
    op.add_column("expenses", sa.Column("warehouse_id", UUID, nullable=True))
    op.create_index("ix_expenses_warehouse_id", "expenses", ["warehouse_id"])


def downgrade() -> None:
    op.drop_index("ix_expenses_warehouse_id", table_name="expenses")
    op.drop_column("expenses", "warehouse_id")
    for t in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{t} ON {t}")
        op.drop_table(t)
