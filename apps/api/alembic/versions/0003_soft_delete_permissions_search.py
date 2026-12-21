"""soft-delete, contraintes, index unaccent, barcodes uniques

Revision ID: 0003_soft_delete_search
Revises: 0002_referentials
Create Date: 2025-01-03
"""
import sqlalchemy as sa

from alembic import op

revision = "0003_soft_delete_search"
down_revision = "0002_referentials"
branch_labels = None
depends_on = None


SOFT_DELETE_TABLES = ("users", "medications", "products", "patients", "customers", "suppliers")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # unaccent() n'est pas IMMUTABLE : PostgreSQL le refuse dans un index.
    # Enveloppe immuable utilisée par les index et par app/services/search.py.
    op.execute("""
        CREATE OR REPLACE FUNCTION f_unaccent(text) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
        AS $$ SELECT public.unaccent('public.unaccent'::regdictionary, $1) $$
    """)

    for t in SOFT_DELETE_TABLES:
        op.add_column(t, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        op.create_index(f"ix_{t}_deleted_at", t, ["deleted_at"])

    op.create_check_constraint("ck_medications_tax_range", "medications",
                               "default_tax_rate >= 0 AND default_tax_rate <= 100")
    op.create_check_constraint("ck_products_tax_range", "products",
                               "default_tax_rate >= 0 AND default_tax_rate <= 100")
    op.create_check_constraint("ck_suppliers_terms_nonneg", "suppliers",
                               "payment_terms_days >= 0 AND lead_time_days >= 0")
    op.create_check_constraint("ck_patients_dob_past", "patients",
                               "dob IS NULL OR dob <= CURRENT_DATE")

    op.execute("""
        CREATE UNIQUE INDEX uq_medications_tenant_barcode
        ON medications (tenant_id, barcode)
        WHERE barcode IS NOT NULL AND barcode <> '' AND deleted_at IS NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_products_tenant_barcode
        ON products (tenant_id, barcode)
        WHERE barcode IS NOT NULL AND barcode <> '' AND deleted_at IS NULL
    """)

    # index trigram sur les champs les plus recherchés
    for table, col in (
        ("medications", "name"),
        ("medications", "dci"),
        ("products", "name"),
        ("patients", "last_name"),
        ("suppliers", "name"),
    ):
        op.execute(
            f"CREATE INDEX ix_{table}_{col}_trgm ON {table} "
            f"USING gin (f_unaccent(lower({col})) gin_trgm_ops)"
        )


def downgrade() -> None:
    for table, col in (("medications", "name"), ("medications", "dci"), ("products", "name"),
                       ("patients", "last_name"), ("suppliers", "name")):
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_{col}_trgm")
    op.execute("DROP INDEX IF EXISTS uq_products_tenant_barcode")
    op.execute("DROP INDEX IF EXISTS uq_medications_tenant_barcode")
    op.drop_constraint("ck_patients_dob_past", "patients", type_="check")
    op.drop_constraint("ck_suppliers_terms_nonneg", "suppliers", type_="check")
    op.drop_constraint("ck_products_tax_range", "products", type_="check")
    op.drop_constraint("ck_medications_tax_range", "medications", type_="check")
    for t in SOFT_DELETE_TABLES:
        op.drop_index(f"ix_{t}_deleted_at", table_name=t)
        op.drop_column(t, "deleted_at")
    op.execute("DROP FUNCTION IF EXISTS f_unaccent(text)")
