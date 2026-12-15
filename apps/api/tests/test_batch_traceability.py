"""Traçabilité : de quel distributeur vient un lot ?"""
from datetime import date, timedelta

from sqlalchemy import text

from app.core.db import SessionLocal
from app.core.security import decode_token


def _po_line_id(tokens, po_id):
    tid = decode_token(tokens["access_token"])["tid"]
    db = SessionLocal()
    try:
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": tid})
        return str(db.execute(
            text("SELECT id FROM purchase_order_lines WHERE purchase_order_id = :po"), {"po": po_id},
        ).scalar())
    finally:
        db.close()


def _receive(client, h, tokens, *, med, sup, wh, loc, lot):
    po = client.post("/api/v1/purchase-orders", headers=h, json={
        "supplier_id": sup["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity_ordered": 10, "unit_cost": 80}],
    }).json()
    assert client.post(f"/api/v1/purchase-orders/{po['id']}/send", headers=h).status_code == 200
    r = client.post(f"/api/v1/purchase-orders/{po['id']}/receipts", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"], "received_at": date.today().isoformat(),
        "lines": [{
            "purchase_order_line_id": _po_line_id(tokens, po["id"]),
            "item_type": "medication", "item_id": med["id"], "lot_number": lot,
            "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
            "quantity_received": 10, "unit_cost": 80,
        }],
    })
    assert r.status_code == 201, r.text
    return po


def test_lot_shows_supplier_and_filters(client, registered, registered_other):
    _, tokens, h = registered
    med = client.post("/api/v1/medications", headers=h,
                      json={"code": "PARA500", "name": "Paracétamol 500 mg"}).json()
    sup_a = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste Delmas"}).json()
    sup_b = client.post("/api/v1/suppliers", headers=h, json={"name": "Distribution Cap-Haïtien"}).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()

    po_a = _receive(client, h, tokens, med=med, sup=sup_a, wh=wh, loc=loc, lot="L-DELMAS-01")
    _receive(client, h, tokens, med=med, sup=sup_b, wh=wh, loc=loc, lot="L-CAP-07")
    manual = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "MANUEL-1",
        "expiry_date": (date.today() + timedelta(days=200)).isoformat(),
    }).json()

    # Recherche par numéro de lot exact (insensible à la casse) : distributeur + commande d'origine
    r = client.get("/api/v1/batches", headers=h, params={"lot_number": "l-delmas-01"})
    assert r.status_code == 200, r.text
    [lot] = r.json()["items"]
    assert lot["supplier_name"] == "Grossiste Delmas"
    assert lot["item_name"] == "Paracétamol 500 mg"
    assert lot["purchase_order_number"] == po_a["order_number"]
    assert lot["received_at"] == date.today().isoformat()

    # Filtre par fournisseur, recherche libre, lots sans fournisseur
    by_sup = client.get("/api/v1/batches", headers=h, params={"supplier_id": sup_b["id"]}).json()
    assert [b["lot_number"] for b in by_sup["items"]] == ["L-CAP-07"]
    by_q = client.get("/api/v1/batches", headers=h, params={"q": "delmas"}).json()
    assert [b["lot_number"] for b in by_q["items"]] == ["L-DELMAS-01"]
    orphans = client.get("/api/v1/batches", headers=h, params={"no_supplier": True}).json()
    assert [b["lot_number"] for b in orphans["items"]] == ["MANUEL-1"]
    sorted_ = client.get("/api/v1/batches", headers=h, params={"sort": "supplier_name"}).json()
    assert [b["supplier_name"] for b in sorted_["items"]] == [
        "Distribution Cap-Haïtien", "Grossiste Delmas", None]

    # Un lot saisi à la main peut recevoir son fournisseur…
    r = client.patch(f"/api/v1/batches/{manual['id']}", headers=h, json={"supplier_id": sup_a["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["supplier_id"] == sup_a["id"]
    # …mais un lot reçu sur commande garde celui de la commande
    r = client.patch(f"/api/v1/batches/{lot['id']}", headers=h, json={"supplier_id": sup_b["id"]})
    assert r.status_code == 409

    # Isolation : l'autre pharmacie ne voit pas ces lots et ne peut pas utiliser ce fournisseur
    _, _, h2 = registered_other
    assert client.get("/api/v1/batches", headers=h2, params={"q": "delmas"}).json()["total"] == 0
    med2 = client.post("/api/v1/medications", headers=h2, json={"code": "X", "name": "X"}).json()
    r = client.post("/api/v1/batches", headers=h2, json={
        "item_type": "medication", "item_id": med2["id"], "lot_number": "B-1",
        "expiry_date": (date.today() + timedelta(days=100)).isoformat(), "supplier_id": sup_a["id"],
    })
    assert r.status_code == 422


def test_medication_list_shows_suppliers(client, registered, registered_other):
    _, tokens, h = registered
    para = client.post("/api/v1/medications", headers=h, json={"code": "P1", "name": "Paracétamol"}).json()
    ibu = client.post("/api/v1/medications", headers=h, json={"code": "I1", "name": "Ibuprofène"}).json()
    client.post("/api/v1/medications", headers=h, json={"code": "Z1", "name": "Zinc"})
    sup_a = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste Delmas"}).json()
    sup_b = client.post("/api/v1/suppliers", headers=h, json={"name": "Distribution Nord"}).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "W", "name": "W"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    po = _receive(client, h, tokens, med=para, sup=sup_a, wh=wh, loc=loc, lot="PA-1")
    _receive(client, h, tokens, med=para, sup=sup_b, wh=wh, loc=loc, lot="PA-2")
    _receive(client, h, tokens, med=ibu, sup=sup_b, wh=wh, loc=loc, lot="IB-1")
    client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": para["id"], "lot_number": "PA-MAN",
        "expiry_date": (date.today() + timedelta(days=90)).isoformat(),
    })

    items = {m["name"]: m for m in client.get("/api/v1/medications", headers=h).json()["items"]}
    assert [s["name"] for s in items["Paracétamol"]["suppliers"]] == ["Distribution Nord", "Grossiste Delmas"]
    assert [s["name"] for s in items["Ibuprofène"]["suppliers"]] == ["Distribution Nord"]
    assert items["Zinc"]["suppliers"] == []

    only_a = client.get("/api/v1/medications", headers=h, params={"supplier_id": sup_a["id"]}).json()
    assert only_a["total"] == 1 and only_a["items"][0]["name"] == "Paracétamol"

    r = client.get(f"/api/v1/medications/{para['id']}/suppliers", headers=h)
    assert r.status_code == 200, r.text
    groups = r.json()
    assert [g["supplier_name"] for g in groups] == ["Distribution Nord", "Grossiste Delmas", None]
    delmas = groups[1]
    assert delmas["lots_count"] == 1 and delmas["quantity_on_hand"] == 10.0
    assert delmas["lots"][0]["lot_number"] == "PA-1"
    assert delmas["lots"][0]["purchase_order_number"] == po["order_number"]
    assert groups[2]["lots"][0]["lot_number"] == "PA-MAN"

    # Isolation : rien de visible depuis l'autre pharmacie
    _, _, h2 = registered_other
    assert client.get(f"/api/v1/medications/{para['id']}/suppliers", headers=h2).status_code == 404


def test_default_supplier_on_medication_form(client, registered, registered_other):
    _, _, h = registered
    sup = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste Delmas"}).json()
    r = client.post("/api/v1/medications", headers=h, json={
        "code": "SAL", "name": "Salbutamol", "default_supplier_id": sup["id"],
    })
    assert r.status_code == 201, r.text
    med = r.json()
    assert med["default_supplier_id"] == sup["id"]

    [row] = client.get("/api/v1/medications", headers=h, params={"q": "Salbutamol"}).json()["items"]
    assert row["suppliers"] == [] and row["default_supplier"] == {"id": sup["id"], "name": "Grossiste Delmas"}
    # Le filtre par fournisseur trouve aussi les articles par leur fournisseur habituel
    assert client.get("/api/v1/medications", headers=h, params={"supplier_id": sup["id"]}).json()["total"] == 1

    # Modification puis retrait depuis le formulaire
    sup2 = client.post("/api/v1/suppliers", headers=h, json={"name": "Distribution Nord"}).json()
    r = client.patch(f"/api/v1/medications/{med['id']}", headers=h, json={"default_supplier_id": sup2["id"]})
    assert r.status_code == 200 and r.json()["default_supplier_id"] == sup2["id"]
    r = client.patch(f"/api/v1/medications/{med['id']}", headers=h, json={"default_supplier_id": None})
    assert r.status_code == 200 and r.json()["default_supplier_id"] is None

    # Produits : même champ
    r = client.post("/api/v1/products", headers=h, json={"sku": "GEL", "name": "Gel", "default_supplier_id": sup["id"]})
    assert r.status_code == 201, r.text
    [p] = client.get("/api/v1/products", headers=h, params={"q": "Gel"}).json()["items"]
    assert p["default_supplier"]["name"] == "Grossiste Delmas"

    # Un fournisseur d'une autre pharmacie est refusé
    _, _, h2 = registered_other
    r = client.post("/api/v1/medications", headers=h2, json={"code": "X", "name": "X", "default_supplier_id": sup["id"]})
    assert r.status_code == 422
