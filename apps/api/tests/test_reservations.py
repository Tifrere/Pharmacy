from datetime import date, timedelta


def _setup(client, h, qty=100):
    med = client.post("/api/v1/medications", headers=h,
                      json={"code": "M-RES", "name": "Med RES"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-RES",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h,
                     json={"code": "W-RES", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": qty,
    })
    return med, batch, wh, loc


def test_reserve_fefo_and_invariant(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)

    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "reference_type": "prescription",
        "ttl_hours": 24,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 10}],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["total_quantity"] == 10
    assert len(body["reservations"]) == 1
    assert body["reservations"][0]["status"] == "active"

    # StockItem.reserved_quantity == 10
    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    reserved = sum(float(i["reserved_quantity"]) for i in items)
    assert reserved == 10


def test_reserve_insufficient_stock(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=5)
    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "ttl_hours": 24,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 10}],
    })
    assert r.status_code == 400


def test_release_by_reference(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)
    ref_id = "00000000-0000-0000-0000-000000000001"

    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "reference_type": "prescription",
        "reference_id": ref_id, "ttl_hours": 24,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 20}],
    })
    assert r.status_code == 201

    r = client.post("/api/v1/stock/release", headers=h, json={
        "reference_type": "prescription", "reference_id": ref_id,
        "reason": "Ordonnance annulée",
    })
    assert r.status_code == 200
    assert r.json()["released"] == 1

    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    reserved = sum(float(i["reserved_quantity"]) for i in items)
    assert reserved == 0


def test_consume_reservation_moves_stock_out(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)

    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "ttl_hours": 24,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 30}],
    })
    assert r.status_code == 201
    res_id = r.json()["reservations"][0]["id"]

    # Avant consommation : quantity=100, reserved=30
    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    assert sum(float(i["quantity"]) for i in items) == 100
    assert sum(float(i["reserved_quantity"]) for i in items) == 30

    r = client.post("/api/v1/stock/consume", headers=h, json={"reservation_id": res_id})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "consumed"

    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    assert sum(float(i["quantity"]) for i in items) == 70
    assert sum(float(i["reserved_quantity"]) for i in items) == 0


def test_expire_due_reservations(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)
    # TTL 1h mais on force l'expiration en DB
    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "ttl_hours": 1,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 5}],
    })
    assert r.status_code == 201

    from sqlalchemy import text

    from app.core.db import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("SET LOCAL ROLE neurynex_service"))
        db.execute(text(
            "UPDATE stock_reservations SET expires_at = NOW() - INTERVAL '1 minute'"
        ))
        db.commit()
    finally:
        db.close()

    r = client.post("/api/v1/stock/reservations/expire", headers=h)
    assert r.status_code == 200
    assert r.json()["expired"] >= 1

    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    assert sum(float(i["reserved_quantity"]) for i in items) == 0
