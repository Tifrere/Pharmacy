import uuid


def _register(client):
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}",
        "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com",
        "admin_password": "SuperSecret123!",
        "admin_full_name": "Admin Test",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201, r.text
    return payload, r.json()


def test_tenant_cannot_see_other_tenant_medications(client):
    # Tenant A crée un médicament
    _, tokens_a = _register(client)
    ha = {"Authorization": f"Bearer {tokens_a['access_token']}"}
    r = client.post("/api/v1/medications", headers=ha, json={"code": "SECRET-A", "name": "Secret A"})
    assert r.status_code == 201
    med_a_id = r.json()["id"]

    # Tenant B ne doit rien voir
    _, tokens_b = _register(client)
    hb = {"Authorization": f"Bearer {tokens_b['access_token']}"}

    r = client.get("/api/v1/medications", headers=hb)
    assert r.status_code == 200
    assert r.json()["total"] == 0

    # Tenant B ne peut pas accéder directement par ID
    r = client.get(f"/api/v1/medications/{med_a_id}", headers=hb)
    assert r.status_code == 404

    # Tenant B ne peut pas modifier l'objet de A
    r = client.patch(f"/api/v1/medications/{med_a_id}", headers=hb, json={"name": "Hack"})
    assert r.status_code == 404

    # Tenant B ne peut pas supprimer l'objet de A
    r = client.delete(f"/api/v1/medications/{med_a_id}", headers=hb)
    assert r.status_code == 404

    # Tenant A voit toujours son médicament intact
    r = client.get(f"/api/v1/medications/{med_a_id}", headers=ha)
    assert r.status_code == 200
    assert r.json()["name"] == "Secret A"


def test_tenant_cannot_see_other_tenant_patients(client):
    _, tokens_a = _register(client)
    ha = {"Authorization": f"Bearer {tokens_a['access_token']}"}
    r = client.post("/api/v1/patients", headers=ha, json={"first_name": "Alice", "last_name": "A"})
    assert r.status_code == 201
    pid = r.json()["id"]

    _, tokens_b = _register(client)
    hb = {"Authorization": f"Bearer {tokens_b['access_token']}"}
    r = client.get(f"/api/v1/patients/{pid}", headers=hb)
    assert r.status_code == 404
    r = client.get("/api/v1/patients", headers=hb)
    assert r.json()["total"] == 0
