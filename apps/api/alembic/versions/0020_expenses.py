"""Gestion des dépenses et des charges d'exploitation.

Catégories et sous-catégories personnalisables, bénéficiaires, statuts avec validation, paiements
partiels, échéances, justificatifs, dépenses récurrentes, multidevise, budgets mensuels.

Les dépenses déjà saisies dans Finance sont reprises : catégorie convertie vers la nouvelle
nomenclature, statut « payée » et un paiement du même montant à la même date.

Revision ID: 0020_expenses
Revises: 0019_offline_mobile_money
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0020_expenses"
down_revision = "0019_offline_mobile_money"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NEW_TABLES = ("expense_categories", "payees", "expense_payments", "expense_attachments",
              "expense_recurrences", "expense_budgets", "expense_settings")

# Anciennes catégories de Finance → nouvelle nomenclature (catégorie, sous-catégorie)
OLD_TO_NEW = {
    "loyer": "location", "salaires": "personnel", "electricite": "energie", "carburant": "energie",
    "transport": "transport", "fournitures": "administration", "entretien": "maintenance",
    "telecom": "telecom", "taxes": "taxes", "banque": "services_financiers", "autre": "autre",
}


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def _tenant():
    return sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        "expense_categories",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("parent_id", UUID, sa.ForeignKey("expense_categories.id", ondelete="CASCADE"), nullable=True,
                  index=True),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("nature", sa.String(10), nullable=False, server_default="variable"),   # fixed | variable
        sa.Column("is_system", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="100"),
        *_ts(),
        sa.UniqueConstraint("tenant_id", "code", name="uq_expense_categories_tenant_code"),
    )
    op.create_table(
        "payees",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="company"),  # company|person|employee|administration|supplier
        sa.Column("supplier_id", UUID, nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("email", sa.String(200), nullable=True),
        sa.Column("tax_id", sa.String(40), nullable=True),
        sa.Column("notes", sa.String(500), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        *_ts(),
    )
    op.create_table(
        "expense_recurrences",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("subcategory_id", UUID, nullable=True),
        sa.Column("payee_id", UUID, nullable=True),
        sa.Column("warehouse_id", UUID, nullable=True),
        sa.Column("amount_currency", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="HTG"),
        sa.Column("nature", sa.String(10), nullable=False, server_default="fixed"),
        sa.Column("payment_method", sa.String(16), nullable=False, server_default="bank"),
        sa.Column("frequency", sa.String(10), nullable=False),        # weekly|monthly|quarterly|yearly
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("end_date", sa.Date, nullable=True),
        sa.Column("next_date", sa.Date, nullable=False),
        sa.Column("due_days", sa.Integer, nullable=False, server_default="0"),
        sa.Column("auto_validate", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_by", UUID, nullable=True),
        *_ts(),
    )

    # Dépenses : colonnes nouvelles. amount reste le montant en HTG (base de tous les calculs).
    cols = [
        sa.Column("number", sa.String(32), nullable=True),
        sa.Column("subcategory_id", UUID, nullable=True),
        sa.Column("payee_id", UUID, nullable=True, index=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="HTG"),
        sa.Column("amount_currency", sa.Numeric(14, 2), nullable=True),
        sa.Column("exchange_rate", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("nature", sa.String(10), nullable=False, server_default="variable"),
        sa.Column("status", sa.String(12), nullable=False, server_default="validated"),
        sa.Column("paid_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("payment_date", sa.Date, nullable=True),
        sa.Column("due_date", sa.Date, nullable=True, index=True),
        sa.Column("funding_source", sa.String(16), nullable=True),
        sa.Column("recurrence_id", UUID, nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", UUID, nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(300), nullable=True),
        sa.Column("cancel_reason", sa.String(300), nullable=True),
        sa.Column("notes", sa.String(1000), nullable=True),
    ]
    for c in cols:
        op.add_column("expenses", c)
    op.alter_column("expenses", "category", type_=sa.String(40))
    op.create_index("ix_expenses_status", "expenses", ["status"])
    op.create_index("uq_expenses_recurrence_date", "expenses", ["recurrence_id", "expense_date"], unique=True,
                    postgresql_where=sa.text("recurrence_id IS NOT NULL AND deleted_at IS NULL"))

    op.create_table(
        "expense_payments",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("expense_id", UUID, sa.ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("paid_on", sa.Date, nullable=False, index=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),            # HTG
        sa.Column("amount_currency", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="HTG"),
        sa.Column("exchange_rate", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("method", sa.String(16), nullable=False),                # cash|bank|moncash|natcash|card|check|other
        sa.Column("source", sa.String(16), nullable=False),                # cash_register|bank|mobile_wallet|other
        sa.Column("source_label", sa.String(120), nullable=True),
        sa.Column("cash_session_id", UUID, nullable=True),
        sa.Column("cash_movement_id", UUID, nullable=True),
        sa.Column("reference", sa.String(128), nullable=True),
        sa.Column("created_by", UUID, nullable=True),
        *_ts(),
    )
    op.create_table(
        "expense_attachments",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("expense_id", UUID, sa.ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("uploaded_by", UUID, nullable=True),
        *_ts(),
    )
    op.create_table(
        "expense_budgets",
        sa.Column("id", UUID, primary_key=True), _tenant(),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("month", sa.Integer, nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("warehouse_id", UUID, nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        *_ts(),
    )
    op.create_index("uq_expense_budgets", "expense_budgets",
                    ["tenant_id", "year", "month", "category",
                     sa.text("coalesce(warehouse_id, '00000000-0000-0000-0000-000000000000'::uuid)")], unique=True)
    op.create_table(
        "expense_settings",
        sa.Column("tenant_id", UUID, sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("approval_threshold", sa.Numeric(14, 2), nullable=True),   # null = pas de validation
        sa.Column("self_approval", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("budget_alert_pct", sa.Integer, nullable=False, server_default="90"),
        sa.Column("receipt_required_above", sa.Numeric(14, 2), nullable=True),
        sa.Column("next_number", sa.Integer, nullable=False, server_default="1"),
        *_ts(),
    )

    for t in NEW_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation_{t} ON {t}
            USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid)
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO neurynex_app")

    # Reprise des dépenses existantes
    case = " ".join(f"WHEN '{o}' THEN '{n}'" for o, n in OLD_TO_NEW.items())
    op.execute(f"UPDATE expenses SET category = CASE category {case} ELSE 'autre' END")
    op.execute("""
        UPDATE expenses SET nature = CASE WHEN category IN ('location', 'personnel', 'telecom', 'assurances')
                                          THEN 'fixed' ELSE 'variable' END,
                            status = 'paid', paid_amount = amount, amount_currency = amount,
                            payment_date = expense_date,
                            funding_source = CASE payment_method WHEN 'cash' THEN 'cash_register'
                                                                 WHEN 'mobile' THEN 'mobile_wallet' ELSE 'bank' END
    """)
    op.execute("""
        INSERT INTO expense_payments (id, tenant_id, expense_id, paid_on, amount, amount_currency, currency,
                                      exchange_rate, method, source, cash_session_id, cash_movement_id, reference,
                                      created_by)
        SELECT gen_random_uuid(), e.tenant_id, e.id, e.expense_date, e.amount, e.amount, 'HTG', 1,
               CASE e.payment_method WHEN 'mobile' THEN 'moncash' ELSE e.payment_method END,
               e.funding_source, e.cash_session_id,
               (SELECT m.id FROM cash_movements m WHERE m.expense_id = e.id LIMIT 1), e.reference, e.created_by
        FROM expenses e
    """)
    op.execute("""
        UPDATE expenses e SET number = sub.num FROM (
            SELECT id, 'DEP-' || to_char(expense_date, 'YYYY') || '-' ||
                   lpad(row_number() OVER (PARTITION BY tenant_id ORDER BY expense_date, created_at)::text, 5, '0') AS num
            FROM expenses) sub
        WHERE sub.id = e.id
    """)
    op.execute("""
        INSERT INTO expense_settings (tenant_id, next_number)
        SELECT t.id, coalesce((SELECT count(*) FROM expenses e WHERE e.tenant_id = t.id), 0) + 1 FROM tenants t
    """)


def downgrade() -> None:
    for t in ("expense_settings", "expense_budgets", "expense_attachments", "expense_payments"):
        op.drop_table(t)
    op.drop_index("uq_expenses_recurrence_date", table_name="expenses")
    op.drop_index("ix_expenses_status", table_name="expenses")
    for c in ("number", "subcategory_id", "payee_id", "currency", "amount_currency", "exchange_rate", "nature",
              "status", "paid_amount", "payment_date", "due_date", "funding_source", "recurrence_id",
              "submitted_at", "approved_by", "approved_at", "rejection_reason", "cancel_reason", "notes"):
        op.drop_column("expenses", c)
    op.drop_table("expense_recurrences")
    op.drop_table("payees")
    op.drop_table("expense_categories")
