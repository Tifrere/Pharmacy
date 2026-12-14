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


def test_soft_delete_medication(client):
    h = _auth(_register(client))
    r = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "Paracétamol"})
    mid = r.json()["id"]

    # DELETE → soft-delete
    assert client.delete(f"/api/v1/medications/{mid}", headers=h).status_code == 204

    # GET → 404 (filtré par deleted_at)
    assert client.get(f"/api/v1/medications/{mid}", headers=h).status_code == 404

    # Liste → ne le contient pas
    assert client.get("/api/v1/medications", headers=h).json()["total"] == 0

    # include_deleted → le contient
    r = client.get("/api/v1/medications?include_deleted=true", headers=h)
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["id"] == mid
