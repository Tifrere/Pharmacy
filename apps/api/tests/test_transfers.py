from datetime import date, timedelta


def test_transfer_full_flow(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()

    # 2 entrepôts
    wh1 = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1"}).json()
    wh2 = client.post("/api/v1/warehouses", headers=h, json={"code": "W2", "name": "W2"}).json()
    for wh in (wh1, wh2):
        z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                        json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
        loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                          json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
        wh["loc"] = loc

    # Stock dans wh1 : 20
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh1["id"], "location_id": wh1["loc"]["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 20,
    })

    # Créer transfert
    r = client.post("/api/v1/transfers", headers=h, json={
        "type": "inter_facility",
        "from_warehouse_id": wh1["id"], "to_warehouse_id": wh2["id"],
        "lines": [{
            "item_type": "medication", "item_id": med["id"],
            "batch_id": batch["id"], "quantity": 8,
        }],
    })
    assert r.status_code == 201
    t = r.json()

    # Ship → wh1 perd 8
    r = client.post(f"/api/v1/transfers/{t['id']}/ship", headers=h)
    assert r.status_code == 200
    qty_wh1 = sum(float(i["quantity"]) for i in client.get("/api/v1/stock", headers=h,
                   params={"warehouse_id": wh1["id"]}).json()["items"])
    assert qty_wh1 == 12

    # Receive → wh2 gagne 8
    r = client.post(f"/api/v1/transfers/{t['id']}/receive", headers=h, json={
        "location_id": wh2["loc"]["id"],
        "lines": [],
    })
    assert r.status_code == 200
    qty_wh2 = sum(float(i["quantity"]) for i in client.get("/api/v1/stock", headers=h,
                   params={"warehouse_id": wh2["id"]}).json()["items"])
    assert qty_wh2 == 8
