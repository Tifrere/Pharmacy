"""Phase 3 : ordonnance → validation → délivrance FEFO, vente POS, registre réglementé, sécurité.

Ces tests n'existaient pas dans le document d'origine (coupé avant la fin de la phase 3).
"""
from datetime import date, timedelta

from tests.conftest import *  # noqa


def _setup(client, h, *, controlled=False):
    """Médicament + 2 lots + entrepôt + stock + prix (250 HTG)."""
    med = client.post("/api/v1/medications", headers=h, json={
        "code": "AMOX500", "name": "Amoxicilline 500 mg", "is_controlled": controlled,
        "requires_prescription": True,
    }).json()
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "OFF", "name": "Officine"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z1", "name": "Z1", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A1", "name": "A1", "zone_id": z["id"]}).json()
    lots = []
    for lot, days, qty in (("LATE", 300, 10), ("SOON", 40, 3)):
        b = client.post("/api/v1/batches", headers=h, json={
            "item_type": "medication", "item_id": med["id"], "lot_number": lot,
            "expiry_date": (date.today() + timedelta(days=days)).isoformat(), "unit_cost": 120,
        }).json()
        r = client.post("/api/v1/stock/movements", headers=h, json={
            "warehouse_id": wh["id"], "location_id": loc["id"], "item_type": "medication",
            "item_id": med["id"], "batch_id": b["id"], "movement_type": "in", "quantity": qty,
        })
        assert r.status_code in (200, 201), r.text
        lots.append(b)
    pl = client.post("/api/v1/pricing/price-lists", headers=h, json={"name": "Public"})
    assert pl.status_code == 201, pl.text
    r = client.post(f"/api/v1/pricing/price-lists/{pl.json()['id']}/items", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "price": 250,
    })
    assert r.status_code == 201, r.text
    patient = client.post("/api/v1/patients", headers=h,
                          json={"first_name": "Marie", "last_name": "Joseph"}).json()
    return med, wh, lots, patient


def _stock(client, h, wh, med):
    r = client.get("/api/v1/stock/by-item", headers=h, params={
        "item_type": "medication", "item_id": med["id"], "warehouse_id": wh["id"],
    })
    assert r.status_code == 200, r.text
    return r.json()


def test_prescription_validate_and_dispense_fefo(client, registered):
    _, _, h = registered
    med, wh, (late, soon), patient = _setup(client, h)

    r = client.post("/api/v1/prescriptions", headers=h, json={
        "patient_id": patient["id"], "issued_date": date.today().isoformat(),
        "prescriber_name": "Dr Pierre", "lines": [{"medication_id": med["id"], "quantity_prescribed": 5}],
    })
    assert r.status_code == 201, r.text
    rx = r.json()
    assert rx["status"] == "received"

    # Pas de délivrance avant validation par un pharmacien
    r = client.post("/api/v1/dispensings", headers=h, json={"prescription_id": rx["id"], "warehouse_id": wh["id"]})
    assert r.status_code in (400, 409, 422), r.text

    r = client.post(f"/api/v1/prescriptions/{rx['id']}/validate", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "validated"

    r = client.post("/api/v1/dispensings", headers=h, json={"prescription_id": rx["id"], "warehouse_id": wh["id"]})
    assert r.status_code == 201, r.text
    disp = r.json()
    assert disp["total_amount"] == 1250.0
    picked = {l["batch_id"]: l["quantity"] for l in disp["lines"]}
    assert picked == {soon["id"]: 3.0, late["id"]: 2.0}   # FEFO : le lot qui périme d'abord

    assert client.get(f"/api/v1/prescriptions/{rx['id']}", headers=h).json()["status"] == "dispensed"
    assert _stock(client, h, wh, med)["total_quantity"] == 8.0


def test_pos_sale_and_void(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)
    r = client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 2}],
        "payments": [{"method": "mobile", "amount": 500}],
    })
    assert r.status_code == 201, r.text
    sale = r.json()
    assert sale["total"] == 500.0
    assert _stock(client, h, wh, med)["total_quantity"] == 11.0

    k = client.get("/api/v1/dashboard/overview?days=7", headers=h).json()["kpis"]
    assert k["sales_today"] == 500.0
    assert k["gross_margin_pct"] == 52.0          # (500 - 2 x 120) / 500

    r = client.post(f"/api/v1/pos/sales/{sale['id']}/void", headers=h)
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/dashboard/overview?days=7", headers=h).json()["kpis"]["sales_today"] == 0


def test_controlled_register_is_immutable(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h, controlled=True)
    r = client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"], "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 1}],
    })
    assert r.status_code == 201, r.text
    reg = client.get("/api/v1/controlled/register", headers=h).json()
    # 2 entrées (mise en stock des 2 lots, écrites au registre) puis 1 sortie
    assert reg["total"] == 3 and reg["items"][0]["direction"] == "out"
    assert sorted(i["direction"] for i in reg["items"]) == ["in", "in", "out"]

    import pytest as _pytest
    from sqlalchemy import text

    from app.core.db import engine
    with _pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("UPDATE controlled_register SET quantity = 0"))


def test_safety_blocks_allergy_without_override(client, registered):
    _, _, h = registered
    med, wh, _, patient = _setup(client, h)
    r = client.post("/api/v1/safety/allergies", headers=h, json={
        "patient_id": patient["id"], "allergen": "Amoxicilline", "severity": "severe",
    })
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"], "patient_id": patient["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 1}],
    })
    assert r.status_code in (400, 409, 422), r.text
    assert _stock(client, h, wh, med)["total_quantity"] == 13.0


def test_cashier_cannot_validate_prescription(client, registered):
    _, _, h = registered
    med, wh, _, patient = _setup(client, h)
    rx = client.post("/api/v1/prescriptions", headers=h, json={
        "patient_id": patient["id"], "issued_date": date.today().isoformat(),
        "lines": [{"medication_id": med["id"], "quantity_prescribed": 1}],
    }).json()
    r = client.post("/api/v1/auth/invite", headers=h, json={
        "email": "caisse@example.com", "full_name": "Caissière", "roles": ["cashier"],
    })
    token = r.json()["token"]
    r = client.post("/api/v1/auth/accept-invite", json={"token": token, "password": "StrongPass1!"})
    hc = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = client.post(f"/api/v1/prescriptions/{rx['id']}/validate", headers=hc)
    assert r.status_code == 403


def test_promotion_and_validity_dates(client, registered):
    """Une liste de prix expirée est ignorée ; une promotion valable est déduite de la vente."""
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)
    today = date.today()

    # Liste plus récente mais expirée : ne doit pas remplacer le prix public (250)
    old = client.post("/api/v1/pricing/price-lists", headers=h, json={
        "name": "Ancienne", "valid_to": (today - timedelta(days=5)).isoformat(),
    }).json()
    client.post(f"/api/v1/pricing/price-lists/{old['id']}/items", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "price": 999,
    })
    # Promotion future : ignorée ; promotion en cours (10 %) : appliquée
    for name, start, value in (("Future", today + timedelta(days=10), 50),
                               ("Décembre", today - timedelta(days=2), 10)):
        r = client.post("/api/v1/pricing/promotions", headers=h, json={
            "name": name, "item_type": "medication", "item_id": med["id"],
            "discount_type": "percent", "discount_value": value, "valid_from": start.isoformat(),
        })
        assert r.status_code == 201, r.text

    r = client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 2}],
    })
    assert r.status_code == 201, r.text
    sale = r.json()
    assert sale["subtotal"] == 500.0
    assert sale["discount"] == 50.0
    assert sale["total"] == 450.0
