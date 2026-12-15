"""Fournisseur habituel sur les médicaments et les produits.

Le fournisseur réel d'une boîte reste celui de son lot (réception de commande) ;
ce champ sert de repère quand aucun lot n'a encore de fournisseur.

Revision ID: 0011_default_supplier
Revises: 0010_rls_app_role
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0011_default_supplier"
down_revision = "0010_rls_app_role"
branch_labels = None
depends_on = None

TABLES = ("medications", "products")


def upgrade() -> None:
    for t in TABLES:
        op.add_column(t, sa.Column("default_supplier_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_foreign_key(
            f"fk_{t}_default_supplier", t, "suppliers",
            ["default_supplier_id"], ["id"], ondelete="SET NULL",
        )
        op.create_index(f"ix_{t}_default_supplier_id", t, ["default_supplier_id"])


def downgrade() -> None:
    for t in TABLES:
        op.drop_index(f"ix_{t}_default_supplier_id", table_name=t)
        op.drop_constraint(f"fk_{t}_default_supplier", t, type_="foreignkey")
        op.drop_column(t, "default_supplier_id")
