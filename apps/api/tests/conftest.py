import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Planificateur de rapports : pas de boucle en arrière-plan pendant les tests (déclenchée à la main)
os.environ.setdefault("SCHEDULER_ENABLED", "false")

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://neurynex:neurynex_dev@localhost:5432/neurynex_pharmacy",
)

engine = create_engine(TEST_DATABASE_URL, future=True)
TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@pytest.fixture(scope="session", autouse=True)
def _setup_db():
    with engine.begin() as conn:
        conn.execute(text("SELECT 1"))
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    # Toutes les tables métier dépendent de tenants (directement ou via leur parent) :
    # TRUNCATE ... CASCADE les vide toutes.
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE tenants RESTART IDENTITY CASCADE"))


@pytest.fixture()
def client():
    from app.core.rate_limit import _buckets
    from app.main import app

    _buckets.clear()  # isole les tests de rate limit
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def registered(client):
    """Retourne (payload, tokens, headers) pour un tenant frais."""
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}", "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com",
        "admin_password": "StrongPass1!",
        "admin_full_name": "Admin Test",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201, r.text
    tokens = r.json()
    return payload, tokens, {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture()
def registered_other(client):
    """Seconde pharmacie, pour les tests d'isolation."""
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}", "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com",
        "admin_password": "StrongPass1!",
        "admin_full_name": "Admin Autre",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201, r.text
    tokens = r.json()
    return payload, tokens, {"Authorization": f"Bearer {tokens['access_token']}"}
