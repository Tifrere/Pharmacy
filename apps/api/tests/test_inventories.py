from datetime import date, timedelta


def test_inventory_variance_flow(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()

    # Stock 100
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 100,
    })

    # Inventaire
    inv = client.post("/api/v1/inventories", headers=h, json={"warehouse_id": wh["id"]}).json()
    # Comptage : 95 (écart 5 → > 1%)
    line_id = inv["lines"][0]["id"]
    client.patch(f"/api/v1/inventories/lines/{line_id}", headers=h, json={"counted_qty": 95})

    # Validation par admin (rôle admin dans le JWT) OK
    r = client.post(f"/api/v1/inventories/{inv['id']}/validate", headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "validated"

    # Stock = 95
    qty = sum(float(i["quantity"]) for i in client.get("/api/v1/stock", headers=h,
               params={"warehouse_id": wh["id"]}).json()["items"])
    assert qty == 95
