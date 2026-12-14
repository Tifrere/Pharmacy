def test_export_does_not_leak_between_tenants(client):
    from tests.conftest import _clean_tables  # noqa
    import uuid

    # Tenant A
    slug_a = f"a-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": "Pharmacie A", "tenant_slug": slug_a,
        "admin_email": f"a-{slug_a}@example.com", "admin_password": "StrongPass1!",
        "admin_full_name": "Admin A",
    })
    ha = {"Authorization": f"Bearer {r.json()['access_token']}"}
    client.post("/api/v1/medications", headers=ha, json={"code": "A-SECRET", "name": "Secret A"})

    # Tenant B
    slug_b = f"b-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": "Pharmacie B", "tenant_slug": slug_b,
        "admin_email": f"b-{slug_b}@example.com", "admin_password": "StrongPass1!",
        "admin_full_name": "Admin B",
    })
    hb = {"Authorization": f"Bearer {r.json()['access_token']}"}
    client.post("/api/v1/medications", headers=hb, json={"code": "B-OK", "name": "OK B"})

    # Export CSV de B ne doit contenir que "OK B"
    r = client.get("/api/v1/exports/medications?fmt=csv", headers=hb)
    assert r.status_code == 200
    assert "Secret A" not in r.text
    assert "OK B" in r.text


def test_counts_isolated(client):
    import uuid
    slug_a = f"a-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": "Pharmacie A", "tenant_slug": slug_a,
        "admin_email": f"a-{slug_a}@example.com", "admin_password": "StrongPass1!", "admin_full_name": "Admin A",
    })
    ha = {"Authorization": f"Bearer {r.json()['access_token']}"}
    client.post("/api/v1/medications", headers=ha, json={"code": "M1", "name": "X"})
    assert client.get("/api/v1/counts", headers=ha).json()["medications"] == 1

    slug_b = f"b-{uuid.uuid4().hex[:8]}"
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": "Pharmacie B", "tenant_slug": slug_b,
        "admin_email": f"b-{slug_b}@example.com", "admin_password": "StrongPass1!", "admin_full_name": "Admin B",
    })
    hb = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/counts", headers=hb).json()["medications"] == 0
