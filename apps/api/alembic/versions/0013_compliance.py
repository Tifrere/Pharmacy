"""Conformité : substances réglementées (DPM/MT + ajouts locaux) et journal immuable.

Revision ID: 0013_compliance
Revises: 0012_cash_finance
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0013_compliance"
down_revision = "0012_cash_finance"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TABLES = ("controlled_substances", "controlled_substance_events")


def upgrade() -> None:
    op.create_table(
        "controlled_substances",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("aliases", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(255), nullable=True),
        sa.Column("to_verify", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_controlled_substances_tenant_key"),
    )
    op.create_table(
        "controlled_substance_events",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("substance_id", UUID, nullable=True, index=True),
        sa.Column("medication_id", UUID, nullable=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("details", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("user_id", UUID, nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    # Journal immuable (même principe que le registre des réglementés)
    op.execute("""
        CREATE OR REPLACE FUNCTION controlled_substance_events_no_modify()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'controlled_substance_events est immuable (%)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER controlled_substance_events_block_update_delete
        BEFORE UPDATE OR DELETE ON controlled_substance_events
        FOR EACH ROW EXECUTE FUNCTION controlled_substance_events_no_modify();
    """)
    # Pas de déclassement d'une substance DPM/MT, même en SQL direct depuis l'application
    op.execute("""
        CREATE OR REPLACE FUNCTION controlled_substances_keep_dpm_mt()
        RETURNS trigger AS $$
        BEGIN
            IF OLD.source = 'dpm_mt' AND (NEW.is_active = false OR NEW.source <> 'dpm_mt') THEN
                RAISE EXCEPTION 'Substance DPM/MT : déclassement interdit';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER controlled_substances_keep_dpm_mt
        BEFORE UPDATE ON controlled_substances
        FOR EACH ROW EXECUTE FUNCTION controlled_substances_keep_dpm_mt();
    """)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{t} ON {t}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO neurynex_app")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS controlled_substances_keep_dpm_mt ON controlled_substances")
    op.execute("DROP FUNCTION IF EXISTS controlled_substances_keep_dpm_mt()")
    op.execute("DROP TRIGGER IF EXISTS controlled_substance_events_block_update_delete ON controlled_substance_events")
    op.execute("DROP FUNCTION IF EXISTS controlled_substance_events_no_modify()")
    for t in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{t} ON {t}")
        op.drop_table(t)
