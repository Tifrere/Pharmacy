def test_warehouse_hierarchy(client, registered):
    _, _, h = registered
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z1", "name": "Z1", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A1", "name": "A1", "zone_id": z["id"]}).json()
    assert loc["code"] == "A1"

    # Duplicate code → 409
    r = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1 bis"})
    assert r.status_code == 409
