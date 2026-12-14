"""RLS effective : rôle applicatif sans contournement de la RLS

Le rôle de connexion (neurynex) est propriétaire des tables, et souvent superutilisateur
dans Docker : PostgreSQL ne lui applique PAS les politiques RLS. Sans ce rôle, l'isolation
entre pharmacies ne reposait que sur les filtres écrits dans chaque requête.

Les sessions métier (tenant_db / tenant_session) font `SET LOCAL ROLE neurynex_app`
au début de chaque transaction : les politiques tenant_isolation_* s'appliquent alors.

Revision ID: 0010_rls_app_role
Revises: 0009_dashboard
Create Date: 2026-12-14
"""
from alembic import op

revision = "0010_rls_app_role"
down_revision = "0009_dashboard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'neurynex_app') THEN
                CREATE ROLE neurynex_app NOLOGIN NOBYPASSRLS;
            END IF;
        END
        $$;
    """)
    op.execute("GRANT neurynex_app TO CURRENT_USER")
    op.execute("GRANT USAGE ON SCHEMA public TO neurynex_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO neurynex_app")
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO neurynex_app")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
               "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO neurynex_app")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
               "GRANT USAGE, SELECT ON SEQUENCES TO neurynex_app")


def downgrade() -> None:
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
               "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM neurynex_app")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public "
               "REVOKE USAGE, SELECT ON SEQUENCES FROM neurynex_app")
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM neurynex_app")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM neurynex_app")
    op.execute("REVOKE USAGE ON SCHEMA public FROM neurynex_app")
