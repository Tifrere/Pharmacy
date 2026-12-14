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


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_register_and_login(client):
    payload, tokens = _register(client)
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    r = client.post(
        "/api/v1/auth/login",
        json={
            "email": payload["admin_email"],
            "password": payload["admin_password"],
            "tenant_slug": payload["tenant_slug"],
        },
    )
    assert r.status_code == 200, r.text


def test_login_wrong_password(client):
    payload, _ = _register(client)
    r = client.post(
        "/api/v1/auth/login",
        json={
            "email": payload["admin_email"],
            "password": "wrong",
            "tenant_slug": payload["tenant_slug"],
        },
    )
    assert r.status_code == 401


def test_me_and_dashboard(client):
    _, tokens = _register(client)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    r = client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200, r.text
    assert "admin" in r.json()["roles"]

    r = client.get("/api/v1/dashboard/kpis", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sales_today"] == 0  # pharmacie vide : KPI réels
    assert "alerts" in body


def test_dashboard_requires_auth(client):
    r = client.get("/api/v1/dashboard/kpis")
    assert r.status_code in (401, 403)  # selon la version de FastAPI
