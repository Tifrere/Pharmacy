import uuid
from datetime import date, timedelta


def _setup(client, h, qty=100):
    med = client.post("/api/v1/medications", headers=h,
                      json={"code": "M-REF", "name": "Med REF"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L-REF",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h,
                     json={"code": "W-REF", "name": "W"}).json()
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


def test_reservations_by_reference_aggregates(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)
    ref_id = str(uuid.uuid4())

    # 2 réservations sur la même référence
    for qty in (10, 15):
        r = client.post("/api/v1/stock/reserve", headers=h, json={
            "warehouse_id": wh["id"], "reference_type": "prescription",
            "reference_id": ref_id, "ttl_hours": 24,
            "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": qty}],
        })
        assert r.status_code == 201

    r = client.get("/api/v1/stock/reservations/by-reference", headers=h, params={
        "reference_type": "prescription", "reference_id": ref_id,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["total_reservations"] == 2
    assert body["total_active_quantity"] == 25
    assert len(body["by_item"]) == 1
    assert body["by_item"][0]["total_quantity_active"] == 25


def test_consume_by_reference(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)
    ref_id = str(uuid.uuid4())

    for qty in (10, 15):
        client.post("/api/v1/stock/reserve", headers=h, json={
            "warehouse_id": wh["id"], "reference_type": "prescription",
            "reference_id": ref_id, "ttl_hours": 24,
            "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": qty}],
        })

    r = client.post("/api/v1/stock/reservations/reference/consume", headers=h, json={
        "reference_type": "prescription", "reference_id": ref_id,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["consumed"] == 2
    assert body["total_quantity"] == 25

    # Stock final = 75, réservations actives = 0
    items = client.get("/api/v1/stock", headers=h,
                       params={"item_id": med["id"]}).json()["items"]
    assert sum(float(i["quantity"]) for i in items) == 75
    assert sum(float(i["reserved_quantity"]) for i in items) == 0


def test_filter_expires_within_hours(client, registered):
    _, _, h = registered
    med, batch, wh, loc = _setup(client, h, qty=100)
    # Réservation qui expire dans 24h (TTL 1h → on force expiry proche)
    r = client.post("/api/v1/stock/reserve", headers=h, json={
        "warehouse_id": wh["id"], "ttl_hours": 1,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 5}],
    })
    assert r.status_code == 201

    r = client.get("/api/v1/stock/reservations", headers=h, params={
        "status": "active", "expires_within_hours": 2,
    })
    assert r.status_code == 200
    assert r.json()["total"] >= 1
