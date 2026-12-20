"""Alertes intelligentes : alertes, réglages, notifications.

Revision ID: 0017_alerts
Revises: 0016_report_schedules
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0017_alerts"
down_revision = "0016_report_schedules"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB
TABLES = ("alerts", "alert_settings", "alert_notifications")


def _tenant(unique=False):
    return sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False,
                     index=not unique, unique=unique)


def _ts(name):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("rule", sa.String(40), nullable=False, index=True),
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("detail", sa.Text, nullable=True),
        sa.Column("action", sa.String(300), nullable=True),
        sa.Column("link", sa.String(200), nullable=True),
        sa.Column("entity_type", sa.String(40), nullable=True),
        sa.Column("entity_id", sa.String(80), nullable=True),
        sa.Column("data", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(14), nullable=False, server_default="open", index=True),
        sa.Column("occurrences", sa.Integer, nullable=False, server_default="1"),
        _ts("first_seen_at"), _ts("last_seen_at"),
        sa.Column("acknowledged_by", UUID, nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ack_note", sa.String(500), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_severity", sa.String(10), nullable=True),
    )
    op.create_index("uq_alerts_open_key", "alerts", ["tenant_id", "dedupe_key"], unique=True,
                    postgresql_where=sa.text("status <> 'resolved'"))
    op.create_table(
        "alert_settings",
        sa.Column("id", UUID, primary_key=True), _tenant(unique=True),
        sa.Column("disabled_rules", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("emails", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("whatsapp_numbers", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("notify_min_severity", sa.String(10), nullable=False, server_default="serious"),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", UUID, nullable=True),
        _ts("updated_at"),
    )
    op.create_table(
        "alert_notifications",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("alert_ids", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("recipient", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        _ts("created_at"),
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
