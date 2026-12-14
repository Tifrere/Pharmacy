from datetime import date, timedelta


def test_stockouts_pdf(client, registered):
    _, _, h = registered
    # Crée une rupture
    med = client.post("/api/v1/medications", headers=h,
                      json={"code": "M-PDF", "name": "Med PDF"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-PDF",
        "expiry_date": (date.today() + timedelta(days=90)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h,
                     json={"code": "W-PDF", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 10,
    })
    # Force reorder_level > 10
    from sqlalchemy import text

    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("SET LOCAL ROLE neurynex_service"))
        db.execute(text("UPDATE stock_items SET reorder_level = 50 WHERE item_id = :id"),
                   {"id": med["id"]})
        db.commit()
    finally:
        db.close()

    r = client.get("/api/v1/reports/stockouts.pdf", headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert "attachment; filename=" in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF-")


def test_expiring_pdf(client, registered):
    _, _, h = registered
    r = client.get("/api/v1/reports/expiring.pdf", headers=h, params={"horizon_days": 30})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF-")
