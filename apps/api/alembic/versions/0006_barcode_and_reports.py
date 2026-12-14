"""index barcode trigram, index expiring

Revision ID: 0006_barcode_and_reports
Revises: 0005_stock_logistics
Create Date: 2025-01-06
"""
from alembic import op

revision = "0006_barcode_and_reports"
down_revision = "0005_stock_logistics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # pg_trgm déjà créé en 0003, unaccent aussi.
    # Index trigram pour recherche rapide de code-barres (exact match OK, mais
    # l'index trigram accélère aussi les recherches partielles éventuelles).
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_warehouse_locations_barcode_trgm
        ON warehouse_locations USING gin (barcode gin_trgm_ops)
        WHERE barcode IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_medications_barcode_trgm
        ON medications USING gin (barcode gin_trgm_ops)
        WHERE barcode IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_products_barcode_trgm
        ON products USING gin (barcode gin_trgm_ops)
        WHERE barcode IS NOT NULL
    """)

    # Index pour le rapport expiring
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_batches_expiry_status
        ON batches (expiry_date, status)
        WHERE deleted_at IS NULL
    """)

    # Index pour le rapport stockouts
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_stock_items_reorder
        ON stock_items (tenant_id, reorder_level)
        WHERE reorder_level IS NOT NULL
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_stock_items_reorder")
    op.execute("DROP INDEX IF EXISTS ix_batches_expiry_status")
    op.execute("DROP INDEX IF EXISTS ix_products_barcode_trgm")
    op.execute("DROP INDEX IF EXISTS ix_medications_barcode_trgm")
    op.execute("DROP INDEX IF EXISTS ix_warehouse_locations_barcode_trgm")
