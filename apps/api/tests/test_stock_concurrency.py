"""Test de concurrence : 2 sorties simultanées sur le même stock."""
import threading
from datetime import date, timedelta


def test_concurrent_out_movements(client, registered):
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

    # Stock initial : 10
    client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
        "movement_type": "in", "quantity": 10,
    })

    results = []

    def attempt():
        r = client.post("/api/v1/stock/movements", headers=h, json={
            "warehouse_id": wh["id"], "location_id": loc["id"],
            "item_type": "medication", "item_id": med["id"], "batch_id": batch["id"],
            "movement_type": "out", "quantity": 8,
        })
        results.append(r.status_code)

    t1 = threading.Thread(target=attempt)
    t2 = threading.Thread(target=attempt)
    t1.start(); t2.start()
    t1.join(); t2.join()

    # Une seule sortie réussit, l'autre échoue (400 ou 409)
    successes = [c for c in results if c in (200, 201)]
    failures = [c for c in results if c >= 400]
    assert len(successes) == 1, f"Résultats: {results}"
    assert len(failures) == 1, f"Résultats: {results}"

    # Le stock restant doit être 2 (pas -6)
    r = client.get("/api/v1/stock", headers=h,
                   params={"item_id": med["id"]})
    qty = sum(float(item["quantity"]) for item in r.json()["items"])
    assert qty == 2, f"Stock final: {qty}"
