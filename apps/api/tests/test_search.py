import uuid


def _register(client):
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": f"Pharmacie {slug}", "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com", "admin_password": "SuperSecret123!",
        "admin_full_name": "Admin",
    })
    assert r.status_code == 201
    return r.json()


def _auth(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_search_unaccent(client):
    h = _auth(_register(client))
    client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "Paracétamol 500mg", "dci": "paracétamol"})
    client.post("/api/v1/medications", headers=h, json={"code": "M2", "name": "Ibuprofène 400mg", "dci": "ibuprofène"})

    # Recherche sans accent doit matcher
    r = client.get("/api/v1/medications?q=paracetamol", headers=h)
    assert r.status_code == 200
    assert r.json()["total"] == 1

    # Recherche avec accent aussi
    r = client.get("/api/v1/medications?q=ibuprofène", headers=h)
    assert r.json()["total"] == 1
