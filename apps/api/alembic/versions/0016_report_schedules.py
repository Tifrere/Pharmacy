"""Rapports planifiés et envois (e-mail, WhatsApp).

Revision ID: 0016_report_schedules
Revises: 0015_reports
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0016_report_schedules"
down_revision = "0015_reports"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB
TABLES = ("report_schedules", "report_deliveries")


def _tenant():
    return sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)


def upgrade() -> None:
    op.add_column("report_executions", sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"))
    op.add_column("report_executions", sa.Column("schedule_id", UUID, nullable=True))
    op.create_table(
        "report_schedules",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("report_code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("period", sa.String(24), nullable=True),
        sa.Column("params", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("frequency", sa.String(8), nullable=False),
        sa.Column("hour", sa.Integer, nullable=False),
        sa.Column("minute", sa.Integer, nullable=False, server_default="0"),
        sa.Column("weekday", sa.Integer, nullable=True),
        sa.Column("day_of_month", sa.Integer, nullable=True),
        sa.Column("emails", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("whatsapp_numbers", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(16), nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("last_execution_id", UUID, nullable=True),
        sa.Column("created_by", UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "report_deliveries",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("execution_id", UUID, sa.ForeignKey("report_executions.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("schedule_id", UUID, nullable=True, index=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("recipient", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("provider_id", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{t} ON {t}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO neurynex_app")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{t} ON {t}")
        op.drop_table(t)
    op.drop_column("report_executions", "schedule_id")
    op.drop_column("report_executions", "trigger")
