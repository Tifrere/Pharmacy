from datetime import date, timedelta


def test_return_controlled_med_not_restocked(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={
        "code": "M-CTRL", "name": "Morphine", "is_controlled": True,
    }).json()
    batch = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 10,
    })

    # Retour avec disposition=restock sur médicament réglementé
    r = client.post("/api/v1/returns", headers=h, json={
        "source_type": "manual", "reason": "client_return",
        "lines": [{
            "item_type": "medication", "item_id": med["id"],
            "batch_id": batch["id"], "quantity": 2, "disposition": "restock",
        }],
    })
    assert r.status_code == 201
    rid = r.json()["id"]

    r = client.post(f"/api/v1/returns/{rid}/process", headers=h)
    assert r.status_code == 200

    # Stock inchangé (10), pas de +2
    qty = sum(float(i["quantity"]) for i in client.get("/api/v1/stock", headers=h,
               params={"item_id": med["id"]}).json()["items"])
    assert qty == 10
