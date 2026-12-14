def test_login_rate_limited(client, registered):
    payload, _, _ = registered
    for _ in range(5):
        client.post("/api/v1/auth/login", json={
            "email": payload["admin_email"], "password": "wrong",
            "tenant_slug": payload["tenant_slug"],
        })
    # 6e tentative → 429
    r = client.post("/api/v1/auth/login", json={
        "email": payload["admin_email"], "password": "wrong",
        "tenant_slug": payload["tenant_slug"],
    })
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_account_locked_after_failures(client, registered):
    """Le lockout est par user (pas par IP) → différent du rate limit."""
    payload, _, _ = registered
    # On simule 5 échecs avec le même user mais une IP différente
    # (X-Forwarded-For) pour éviter le 429 du rate limit par IP.
    from app.core.rate_limit import _buckets
    for i in range(5):
        _buckets.clear()
        client.post(
            "/api/v1/auth/login",
            headers={"X-Forwarded-For": f"10.0.0.{i}"},
            json={"email": payload["admin_email"], "password": "wrong", "tenant_slug": payload["tenant_slug"]},
        )
    _buckets.clear()
    r = client.post("/api/v1/auth/login", json={
        "email": payload["admin_email"], "password": "wrong",
        "tenant_slug": payload["tenant_slug"],
    })
    # Compte verrouillé → 423
    assert r.status_code == 423
