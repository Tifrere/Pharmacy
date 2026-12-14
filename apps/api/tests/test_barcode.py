from datetime import date, timedelta


def test_by_barcode_location(client, registered):
    _, _, h = registered
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z1", "name": "Z1", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h, json={
        "code": "A1", "name": "Rayon A1", "barcode": "LOC-A1-0001", "zone_id": z["id"],
    }).json()

    r = client.get("/api/v1/stock/by-barcode", headers=h, params={"code": "LOC-A1-0001"})
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "location"
    assert body["location_id"] == loc["id"]
    assert body["warehouse_id"] == wh["id"]


def test_by_barcode_medication_aggregates_fefo(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={
        "code": "M1", "name": "Paracétamol", "barcode": "MED-100001",
    }).json()
    # 2 lots : L2 expire plus tôt que L1
    b1 = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    b2 = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L2",
        "expiry_date": (date.today() + timedelta(days=30)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z1", "name": "Z1", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A1", "name": "A1", "zone_id": z["id"]}).json()
    for b, qty in [(b1, 10), (b2, 5)]:
        client.post("/api/v1/stock/movements", headers=h, json={
            "warehouse_id": wh["id"], "location_id": loc["id"],
            "item_type": "medication", "item_id": med["id"], "batch_id": b["id"],
            "movement_type": "in", "quantity": qty,
        })

    r = client.get("/api/v1/stock/by-barcode", headers=h, params={"code": "MED-100001"})
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "medication"
    assert body["available_quantity"] == 15
    # lots triés par expiry_date croissante
    assert body["lots"][0]["lot_number"] == "L2"
    assert body["lots"][1]["lot_number"] == "L1"


def test_by_barcode_unknown(client, registered):
    _, _, h = registered
    r = client.get("/api/v1/stock/by-barcode", headers=h, params={"code": "ZZZ"})
    assert r.status_code == 200
    assert r.json()["kind"] == "unknown"


def test_by_item_aggregates(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=90)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 42,
    })

    r = client.get("/api/v1/stock/by-item", headers=h, params={
        "item_type": "medication", "item_id": med["id"],
    })
    assert r.status_code == 200
    assert r.json()["available_quantity"] == 42
    assert len(r.json()["lots"]) == 1
