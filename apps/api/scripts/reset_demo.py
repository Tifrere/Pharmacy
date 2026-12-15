"""Script CLI : python -m scripts.reset_demo --yes

Efface TOUTES les pharmacies de la base puis recharge les données de démonstration
(pharmacies demo et demo2, stock, fournisseurs, 90 jours de ventes pour le tableau de bord).
Réservé au développement : refuse de tourner si ENV n'est pas « dev ».
"""
import argparse
import sys

from sqlalchemy import create_engine, select, text

from app.core.config import settings
from app.core.db import SessionLocal
from app.models.tenant import Tenant
from app.services.seed import seed_demo, seed_demo_second, seed_stock_demo
from app.services.seed_dashboard_demo import seed_dashboard_demo


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="confirme l'effacement des données")
    args = parser.parse_args()

    if settings.ENV != "dev":
        print(f"Refusé : ENV={settings.ENV}. Ce script efface toutes les données (dev uniquement).")
        return 1
    if not args.yes:
        print("Ce script efface toutes les pharmacies de la base. Relancez avec --yes pour confirmer.")
        return 1

    engine = create_engine(settings.DATABASE_URL, future=True)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE tenants RESTART IDENTITY CASCADE"))
    engine.dispose()
    print("Base vidée.")

    with SessionLocal() as db:
        print(seed_demo(db, tenant_slug="demo"))
        print(seed_stock_demo(db, tenant_slug="demo"))
        print(seed_demo_second(db))

    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant.id)})
        seed_dashboard_demo(db, tenant.id)
        db.commit()

    print("Données de démonstration rechargées. Connexion : demo / admin.demo@example.com / demo12345")
    return 0


if __name__ == "__main__":
    sys.exit(main())
