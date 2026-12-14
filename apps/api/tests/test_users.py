def test_invite_and_accept_user(client, registered):
    _, _, h_admin = registered

    # Admin invite un pharmacien
    r = client.post("/api/v1/auth/invite", headers=h_admin, json={
        "email": "pharma@example.com", "full_name": "Pharmacien Test", "roles": ["pharmacist"],
    })
    assert r.status_code == 201, r.text
    token = r.json()["token"]

    # L'utilisateur accepte
    r = client.post("/api/v1/auth/accept-invite", json={
        "token": token, "password": "StrongPass1!",
    })
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]

    # Admin voit maintenant 2 users
    r = client.get("/api/v1/users", headers=h_admin)
    assert r.status_code == 200
    assert r.json()["total"] == 2


def test_cashier_cannot_invite(client, registered):
    _, _, h_admin = registered
    r = client.post("/api/v1/auth/invite", headers=h_admin, json={
        "email": "cash@example.com", "full_name": "Cashier", "roles": ["cashier"],
    })
    token = r.json()["token"]
    r = client.post("/api/v1/auth/accept-invite", json={"token": token, "password": "StrongPass1!"})
    h_cash = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # Cashier tente d'inviter → 403
    r = client.post("/api/v1/auth/invite", headers=h_cash, json={
        "email": "other@example.com", "full_name": "Xavier", "roles": ["admin"],
    })
    assert r.status_code == 403


def test_admin_cannot_remove_own_admin_role(client, registered):
    _, tokens, h_admin = registered
    me = client.get("/api/v1/auth/me", headers=h_admin).json()
    r = client.patch(f"/api/v1/users/{me['id']}", headers=h_admin, json={"roles": ["cashier"]})
    assert r.status_code == 400


def test_weak_password_rejected(client):
    r = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": "X", "tenant_slug": "x-weak",
        "admin_email": "a@example.com", "admin_password": "weak", "admin_full_name": "A",
    })
    assert r.status_code == 422


def test_invite_unknown_role_rejected(client, registered):
    _, _, h_admin = registered
    r = client.post("/api/v1/auth/invite", headers=h_admin, json={
        "email": "x@example.com", "full_name": "X", "roles": ["god"],
    })
    assert r.status_code == 422
