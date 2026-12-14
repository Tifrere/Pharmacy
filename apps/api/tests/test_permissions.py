import uuid


def _register(client):
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}", "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com", "admin_password": "SuperSecret123!",
        "admin_full_name": "Admin",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201
    return payload, r.json()


def _auth(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_cashier_cannot_create_medication(client):
    payload, tokens_admin = _register(client)
    ha = _auth(tokens_admin)

    # Admin crée un cashier dans le même tenant
    # (on n'a pas d'endpoint users dans Phase 1, donc on insère via SQL)
    from sqlalchemy import text

    from app.core.db import SessionLocal
    from app.core.security import hash_password

    db = SessionLocal()
    try:
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tokens_admin["access_token"] and ""})
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(payload["tenant_slug"])})
        # Plus simple : on récupère le tenant_id depuis le token décodé
        from app.core.security import decode_token
        tid = decode_token(tokens_admin["access_token"])["tid"]
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tid})
        db.execute(
            text("""
                INSERT INTO users (tenant_id, email, password_hash, full_name, is_active, roles)
                VALUES (:tid, :email, :ph, 'Cashier', true, ARRAY['cashier']::varchar[])
            """),
            {"tid": tid, "email": f"cashier-{tid}@example.com", "ph": hash_password("cashier12345")},
        )
        db.commit()
    finally:
        db.close()

    # Login cashier
    r = client.post("/api/v1/auth/login", json={
        "email": f"cashier-{tid}@example.com", "password": "cashier12345",
        "tenant_slug": payload["tenant_slug"],
    })
    assert r.status_code == 200, r.text
    hc = _auth(r.json())

    # Cashier lit OK
    assert client.get("/api/v1/medications", headers=hc).status_code == 200
    # Cashier ne peut PAS créer
    r = client.post("/api/v1/medications", headers=hc, json={"code": "X", "name": "Y"})
    assert r.status_code == 403

    # Admin peut
    r = client.post("/api/v1/medications", headers=ha, json={"code": "X", "name": "Y"})
    assert r.status_code == 201
