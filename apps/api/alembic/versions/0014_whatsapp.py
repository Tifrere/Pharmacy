"""WhatsApp AI : canal, conversations, messages, demandes à valider.

Revision ID: 0014_whatsapp
Revises: 0013_compliance
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0014_whatsapp"
down_revision = "0013_compliance"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TABLES = ("whatsapp_channels", "whatsapp_conversations", "whatsapp_messages", "whatsapp_requests")


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _tenant():
    return sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        "whatsapp_channels",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("provider", sa.String(16), nullable=False, server_default="demo"),
        sa.Column("external_id", sa.String(64), nullable=True, unique=True),
        sa.Column("display_phone", sa.String(32), nullable=True),
        sa.Column("ai_mode", sa.String(8), nullable=False, server_default="auto"),
        sa.Column("pharmacy_info", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        *_ts(),
    )
    op.create_table(
        "whatsapp_conversations",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("channel_id", UUID, sa.ForeignKey("whatsapp_channels.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("wa_phone", sa.String(32), nullable=False, index=True),
        sa.Column("contact_name", sa.String(120), nullable=True),
        sa.Column("status", sa.String(8), nullable=False, server_default="ai"),
        sa.Column("handoff_reason", sa.String(255), nullable=True),
        sa.Column("unread", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True, index=True),
        *_ts(),
        sa.UniqueConstraint("channel_id", "wa_phone", name="uq_whatsapp_conversations_channel_phone"),
    )
    op.create_table(
        "whatsapp_messages",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("conversation_id", UUID, sa.ForeignKey("whatsapp_conversations.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("author", sa.String(8), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("provider_message_id", sa.String(128), nullable=True, index=True),
        sa.Column("ai_meta", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "whatsapp_requests",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("conversation_id", UUID, sa.ForeignKey("whatsapp_conversations.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("items", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("needs_prescription", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("decided_by", UUID, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text, nullable=True),
        *_ts(),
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
