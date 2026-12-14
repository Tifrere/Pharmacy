from datetime import date, timedelta


def _setup_stock(client, h, qty=100, reorder=150, expiry_days=30, code="M1"):
    med = client.post("/api/v1/medications", headers=h, json={"code": code, "name": f"Med {code}"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": f"LOT-{code}",
        "expiry_date": (date.today() + timedelta(days=expiry_days)).isoformat(),
        "unit_cost": 4.5,
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": f"W-{code}", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": qty,
    })
    # set reorder_level via DB (pas d'endpoint dédié Phase 2)
    # On récupère tenant_id depuis le token
    return med, batch, wh, loc


def test_stockout_report(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M-SO", "name": "Med SO"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-SO",
        "expiry_date": (date.today() + timedelta(days=60)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W-SO", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 100,
    })

    # Force reorder_level=150 en DB
    from sqlalchemy import text

    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("SET LOCAL ROLE neurynex_service"))
        db.execute(text(
            "UPDATE stock_items SET reorder_level = 150 WHERE item_id = :id"
        ), {"id": med["id"]})
        db.commit()
    finally:
        db.close()

    r = client.get("/api/v1/reports/stockouts", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total_lines"] == 1
    line = body["lines"][0]
    assert line["item_id"] == med["id"]
    assert line["shortfall"] == 50.0
    assert line["suggested_order_qty"] >= 50


def test_expiring_report_buckets(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M-EXP", "name": "Med EXP"}).json()
    # lot expiré
    b_exp = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-EXP",
        "expiry_date": (date.today() - timedelta(days=5)).isoformat(),
    }).json()
    # lot proche (J+5)
    b_j5 = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-J5",
        "expiry_date": (date.today() + timedelta(days=5)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    for b in (b_exp, b_j5):
        client.post("/api/v1/stock/movements", headers=h, json={
            "warehouse_id": wh["id"], "location_id": loc["id"],
            "item_type": "medication", "item_id": med["id"], "batch_id": b["id"],
            "movement_type": "in", "quantity": 10,
        })

    r = client.get("/api/v1/reports/expiring", headers=h, params={"horizon_days": 30})
    assert r.status_code == 200
    body = r.json()
    assert body["total_lines"] == 2
    buckets = {l["bucket"] for l in body["lines"]}
    assert "expired" in buckets
    assert "j0_j7" in buckets
