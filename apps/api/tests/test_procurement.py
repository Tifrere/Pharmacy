from datetime import date, timedelta


def test_po_full_flow(client, registered):
    _, _, h = registered
    med = client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "X"}).json()
    sup = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste A"}).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()

    # 1. Créer PO draft
    r = client.post("/api/v1/purchase-orders", headers=h, json={
        "supplier_id": sup["id"],
        "lines": [{
            "item_type": "medication", "item_id": med["id"],
            "quantity_ordered": 50, "unit_cost": 3.0, "tax_rate": 5,
        }],
    })
    assert r.status_code == 201
    po = r.json()
    assert po["status"] == "draft"

    # 2. Envoyer
    assert client.post(f"/api/v1/purchase-orders/{po['id']}/send", headers=h).status_code == 200

    # 3. Récupérer la ligne
    from sqlalchemy import text

    from app.core.db import SessionLocal
    from app.core.security import decode_token
    tid = decode_token(registered[1]["access_token"])["tid"]
    db = SessionLocal()
    try:
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tid})
        line_id = db.execute(
            text("SELECT id FROM purchase_order_lines WHERE purchase_order_id = :po"),
            {"po": po["id"]},
        ).scalar()
    finally:
        db.close()

    # 4. Réception partielle : 20 sur 50
    r = client.post(f"/api/v1/purchase-orders/{po['id']}/receipts", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "received_at": date.today().isoformat(),
        "lines": [{
            "purchase_order_line_id": str(line_id),
            "item_type": "medication", "item_id": med["id"],
            "lot_number": "LOT-REC-1",
            "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
            "quantity_received": 20, "unit_cost": 3.0,
        }],
    })
    assert r.status_code == 201
    assert r.json()["po_status"] == "partial"

    # 5. Stock → 20
    items = client.get("/api/v1/stock", headers=h, params={"item_id": med["id"]}).json()["items"]
    assert sum(float(i["quantity"]) for i in items) == 20

    # 6. Réception du reste
    r = client.post(f"/api/v1/purchase-orders/{po['id']}/receipts", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"],
        "received_at": date.today().isoformat(),
        "lines": [{
            "purchase_order_line_id": str(line_id),
            "item_type": "medication", "item_id": med["id"],
            "lot_number": "LOT-REC-2",
            "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
            "quantity_received": 30, "unit_cost": 3.0,
        }],
    })
    assert r.status_code == 201
    assert r.json()["po_status"] == "received"
