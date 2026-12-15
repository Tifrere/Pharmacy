"""Écran Prix : grille par liste, saisie (un prix par article), coefficient sur coût, prix dans les listes."""
from datetime import date, timedelta

from tests.conftest import *  # noqa


def _med(client, h, code, name, cost=None):
    m = client.post("/api/v1/medications", headers=h, json={"code": code, "name": name}).json()
    if cost is not None:
        r = client.post("/api/v1/batches", headers=h, json={
            "item_type": "medication", "item_id": m["id"], "lot_number": f"L-{code}",
            "expiry_date": (date.today() + timedelta(days=300)).isoformat(), "unit_cost": cost})
        assert r.status_code == 201, r.text
    return m


def test_price_grid_upsert_coefficient_and_lists(client, registered, registered_other):
    _, _, h = registered
    a = _med(client, h, "PARA", "Paracétamol 500 mg", cost=40)
    _med(client, h, "IBU", "Ibuprofène 400 mg", cost=63)
    _med(client, h, "SANS", "Sans coût")
    pl = client.post("/api/v1/pricing/price-lists", headers=h, json={"name": "Prix public"}).json()

    grid = client.get(f"/api/v1/pricing/price-lists/{pl['id']}/grid", headers=h).json()
    assert grid["total"] == 3 and grid["missing_total"] == 3

    # Saisie puis correction : une seule ligne par article, marge calculée sur le dernier coût
    for price in (90, 100):
        r = client.post(f"/api/v1/pricing/price-lists/{pl['id']}/items", headers=h,
                        json={"item_type": "medication", "item_id": a["id"], "price": price})
        assert r.status_code == 201, r.text
    assert r.json()["margin_pct"] == 60.0
    lists = client.get("/api/v1/pricing/price-lists", headers=h).json()
    assert lists[0]["item_count"] == 1 and lists[0]["is_valid_today"]

    # Coefficient sur les articles sans prix : b reçoit 63 × 1,6 = 100,8 → 100 ; c ignoré (pas de coût)
    r = client.post(f"/api/v1/pricing/price-lists/{pl['id']}/apply-coefficient", headers=h,
                    json={"coefficient": 1.6, "rounding": 5})
    assert r.json() == {"updated": 1, "skipped_without_cost": 1}
    grid = client.get(f"/api/v1/pricing/price-lists/{pl['id']}/grid", headers=h, params={"missing": True}).json()
    assert [i["name"] for i in grid["items"]] == ["Sans coût"]

    # Promotion : visible dans la grille et dans la liste des médicaments
    client.post("/api/v1/pricing/promotions", headers=h, json={
        "name": "-10 %", "item_type": "medication", "item_id": a["id"], "discount_type": "percent",
        "discount_value": 10})
    meds = {m["code"]: m for m in client.get("/api/v1/medications", headers=h).json()["items"]}
    assert meds["PARA"]["price"] == 100 and meds["PARA"]["promo_price"] == 90
    assert meds["IBU"]["price"] == 100 and meds["SANS"]["price"] is None
    promos = client.get("/api/v1/pricing/promotions", headers=h).json()
    assert promos[0]["item_name"] == "Paracétamol 500 mg" and promos[0]["running"]
    r = client.patch(f"/api/v1/pricing/promotions/{promos[0]['id']}", headers=h, json={"is_active": False})
    assert r.status_code == 200
    meds = {m["code"]: m for m in client.get("/api/v1/medications", headers=h).json()["items"]}
    assert meds["PARA"]["promo_price"] is None

    # Liste désactivée → plus de prix appliqué ; retrait d'un prix
    client.patch(f"/api/v1/pricing/price-lists/{pl['id']}", headers=h, json={"is_active": False})
    assert client.get("/api/v1/medications", headers=h).json()["items"][0]["price"] is None
    r = client.delete(f"/api/v1/pricing/price-lists/{pl['id']}/items/medication/{a['id']}", headers=h)
    assert r.status_code == 204
    assert client.get("/api/v1/pricing/price-lists", headers=h).json()[0]["item_count"] == 1

    # Isolation : l'autre pharmacie ne voit pas la liste
    _, _, h2 = registered_other
    assert client.get(f"/api/v1/pricing/price-lists/{pl['id']}/grid", headers=h2).status_code == 404
    assert client.get("/api/v1/pricing/price-lists", headers=h2).json() == []
