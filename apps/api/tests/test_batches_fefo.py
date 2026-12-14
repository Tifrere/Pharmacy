from datetime import date, timedelta

from tests.conftest import *  # noqa


def test_fefo_picks_earliest_expiry(client, registered):
    _, _, h = registered
    # Crée un médicament
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    # 2 lots avec dates différentes
    b1 = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L1",
        "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
    }).json()
    b2 = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "L2",
        "expiry_date": (date.today() + timedelta(days=60)).isoformat(),
    }).json()
    # Entrepôt + emplacement
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W1", "name": "W1"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z1", "name": "Z1", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A1", "name": "A1", "zone_id": z["id"]}).json()

    # Stock : b2 (expire bientôt) reçoit 5, b1 reçoit 10
    for b, qty in [(b1, 10), (b2, 5)]:
        client.post("/api/v1/stock/movements", headers=h, json={
            "warehouse_id": wh["id"], "location_id": loc["id"],
            "item_type": "medication", "item_id": med["id"], "batch_id": b["id"],
            "movement_type": "in", "quantity": qty,
        })

    # FEFO pick 7 → doit prendre 5 du lot b2 + 2 du lot b1
    r = client.get("/api/v1/stock/fefo-pick", headers=h, params={
        "warehouse_id": wh["id"], "item_type": "medication",
        "item_id": med["id"], "quantity": 7,
    })
    assert r.status_code == 200
    picks = r.json()["picks"]
    assert len(picks) == 2
    assert picks[0]["batch_id"] == b2["id"]
    assert picks[0]["quantity"] == 5
    assert picks[1]["batch_id"] == b1["id"]
    assert picks[1]["quantity"] == 2


def test_out_expired_batch_rejected(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    b = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "EXP",
        "expiry_date": (date.today() - timedelta(days=1)).isoformat(),
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()

    # in OK
    r = client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": b["id"],
        "movement_type": "in", "quantity": 5,
    })
    assert r.status_code == 201

    # out impossible (expiré)
    r = client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": b["id"],
        "movement_type": "out", "quantity": 1,
    })
    assert r.status_code == 400
