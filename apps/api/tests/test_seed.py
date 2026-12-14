from sqlalchemy import text

from app.core.db import SessionLocal
from app.services.seed import seed_demo


def test_seed_demo_idempotent():
    db = SessionLocal()
    try:
        # Nettoie un éventuel seed précédent
        db.execute(text("DELETE FROM tenants WHERE slug = 'seed-test'"))
        db.commit()

        r1 = seed_demo(db, tenant_slug="seed-test")
        assert r1["created"] is True
        assert r1["counts"]["medications"] == 10
        assert r1["counts"]["patients"] == 5

        r2 = seed_demo(db, tenant_slug="seed-test")
        assert r2["created"] is False

        # Nettoyage
        db.execute(text("DELETE FROM tenants WHERE slug = 'seed-test'"))
        db.commit()
    finally:
        db.close()
