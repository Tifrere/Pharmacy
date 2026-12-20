"""Optimisation des stocks, multisite, rentabilité par site, simulation financière, modèles personnalisés."""
from datetime import date, timedelta

from app.services.ai import simulation as sim
from tests.conftest import *  # noqa
from tests.test_cash_finance import _cashier
from tests.test_pharmacy_ai import _scenario


def _depot(client, h, med, qty=100):
    wh = client.post("/api/v1/warehouses", headers=h, json={"code": "DEP", "name": "Dépôt central",
                                                            "type": "reserve"}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "DZ", "name": "DZ", "warehouse_id": wh["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "D1", "name": "D1", "zone_id": z["id"]}).json()
    b = client.post("/api/v1/batches", headers=h, json={
        "item_type": "medication", "item_id": med["id"], "lot_number": "DEP-1",
        "expiry_date": (date.today() + timedelta(days=400)).isoformat(), "unit_cost": 118}).json()
    r = client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc["id"], "item_type": "medication", "item_id": med["id"],
        "batch_id": b["id"], "movement_type": "in", "quantity": qty})
    assert r.status_code in (200, 201), r.text
    return wh, b


def test_optimization_and_multisite(client, registered):
    _, _, h = registered
    med, prod = _scenario(client, h)               # officine : 4 Amoxicilline, 9 vendues aujourd'hui
    depot, lot = _depot(client, h, med)
    o = client.get("/api/v1/intelligence/stock-optimization", headers=h)
    assert o.status_code == 200, o.text
    o = o.json()
    shop = next(r for r in o["rows"] if r["item_id"] == med["id"] and r["site_type"] == "Officine")
    dep = next(r for r in o["rows"] if r["item_id"] == med["id"] and r["site_type"] == "Dépôt")
    assert shop["status"] == "sous_min" and shop["min"] > 4 and shop["max"] >= shop["min"]
    assert dep["stock"] == 100 and dep["daily_demand"] == shop["daily_demand"]
    creme = next(r for r in o["rows"] if r["item_id"] == prod["id"])
    assert creme["status"] == "dormant" and creme["excess_value"] == 15000
    assert o["totals"]["dormant_value"] >= 15000

    m = client.get("/api/v1/intelligence/multisite", headers=h).json()
    [reco] = [r for r in m["recommendations"] if r["item_id"] == med["id"]]
    assert reco["kind"] == "equilibrage" and reco["from_warehouse_id"] == depot["id"]
    assert reco["batch_id"] == lot["id"] and 0 < reco["quantity"] <= 100
    assert {s["name"] for s in m["sites"]} >= {"Dépôt central", "Officine"}

    # Seuils appliqués → alerte « site sous son seuil min »
    assert client.post("/api/v1/intelligence/stock-optimization/apply", headers=h, json={}).json()["applied"] >= 1
    client.post("/api/v1/alerts/evaluate", headers=h)
    assert any(a["rule"] == "site_below_min" for a in client.get("/api/v1/alerts", headers=h).json())

    r = client.post("/api/v1/intelligence/multisite/transfers", headers=h, json={"lines": [
        {k: reco[k] for k in ("from_warehouse_id", "to_warehouse_id", "item_type", "item_id", "batch_id", "quantity")}]})
    assert r.status_code == 201, r.text
    tr = client.get("/api/v1/transfers", headers=h, params={"status": "draft"}).json()["items"]
    assert len(tr) == 1 and tr[0]["type"] == "inter_facility"
    # Le transfert en brouillon est compté : plus de recommandation en double
    m = client.get("/api/v1/intelligence/multisite", headers=h).json()
    assert all(r["item_id"] != med["id"] for r in m["recommendations"])

    # Seuils : appliqués automatiquement, seuil manuel jamais écrasé
    assert client.post("/api/v1/intelligence/stock-optimization/apply", headers=h, json={}).json()["applied"] >= 1
    key = {"warehouse_id": shop["warehouse_id"], "item_type": "medication", "item_id": med["id"]}
    assert client.put("/api/v1/intelligence/stock-policies", headers=h,
                      json=key | {"min_qty": 10, "max_qty": 5}).status_code == 422
    assert client.put("/api/v1/intelligence/stock-policies", headers=h,
                      json=key | {"min_qty": 2, "max_qty": 3}).status_code == 200
    client.post("/api/v1/intelligence/stock-optimization/apply", headers=h, json={})
    o = client.get("/api/v1/intelligence/stock-optimization", headers=h).json()
    shop = next(r for r in o["rows"] if r["item_id"] == med["id"] and r["site_type"] == "Officine")
    assert shop["min"] == 2 and shop["max"] == 3 and shop["policy"] == "manual" and shop["status"] == "ok"

    hc = _cashier(client, h)
    assert client.get("/api/v1/intelligence/stock-optimization", headers=hc).status_code == 403
    assert client.post("/api/v1/intelligence/multisite/transfers", headers=hc, json={"lines": [
        {k: reco[k] for k in ("from_warehouse_id", "to_warehouse_id", "item_type", "item_id", "batch_id",
                              "quantity")}]}).status_code == 403


def test_profitability_by_site(client, registered):
    _, _, h = registered
    med, _ = _scenario(client, h)
    depot, _ = _depot(client, h, med)
    shop_id = client.get("/api/v1/warehouses", headers=h).json()
    shop_id = next(w["id"] for w in (shop_id["items"] if isinstance(shop_id, dict) else shop_id) if w["code"] == "OFF")
    today = date.today().isoformat()
    for wid, amount in ((shop_id, 300), (None, 1000)):
        r = client.post("/api/v1/finance/expenses", headers=h, json={
            "expense_date": today, "category": "loyer", "description": "Loyer", "amount": amount,
            "payment_method": "bank", "warehouse_id": wid})
        assert r.status_code == 201, r.text
    p = client.get("/api/v1/intelligence/profitability", headers=h,
                   params={"from": (date.today() - timedelta(days=2)).isoformat(), "to": today}).json()
    shop = next(s for s in p["sites"] if s["warehouse_id"] == shop_id)
    dep = next(s for s in p["sites"] if s["warehouse_id"] == depot["id"])
    assert shop["cogs"] == 9 * 120 and shop["direct"] == 300
    assert shop["shared"] == 1000 and dep["shared"] == 0          # au prorata du CA : le dépôt ne vend pas
    assert shop["net_result"] == round(shop["gross_margin"] - 300 - 1000, 2)
    assert shop["top_items"][0]["item_id"] == med["id"]
    eq = client.get("/api/v1/intelligence/profitability", headers=h,
                    params={"from": today, "to": today, "allocation": "equal"}).json()
    assert {s["shared"] for s in eq["sites"]} == {500}
    assert round(sum(s["net_result"] for s in eq["sites"]), 2) == eq["totals"]["net_result"]
    hc = _cashier(client, h)
    assert client.get("/api/v1/intelligence/profitability", headers=hc).status_code == 403


def test_simulation_projection():
    base = {"sales_ht": 100000.0, "cogs": 60000.0, "expenses": 30000.0, "seasonal": [1.0] * 12}
    start = date(2027, 1, 1)
    p = sim.ScenarioParams(horizon=12)
    r = sim.project(base, p, start)
    assert r["totals"]["result"] == 12 * 10000 and r["totals"]["delta_result"] == 0
    r = sim.project(base, sim.ScenarioParams(price_pct=10), start)
    assert r["months"][0]["sales"] == 110000 and r["months"][0]["result"] == 20000
    # Élasticité : +10 % de prix avec élasticité -1 → volume -10 %
    r = sim.project(base, sim.ScenarioParams(price_pct=10, elasticity=-1), start)
    assert abs(r["months"][0]["sales"] - 99000) < 0.01
    # Taux de change : 50 % des achats en USD, HTG -20 % → coût +10 %
    r = sim.project(base, sim.ScenarioParams(usd_share_pct=50, fx_pct=20), start)
    assert abs(r["months"][0]["result"] - 4000) < 0.01
    # Investissement remboursé par une nouvelle activité
    p = sim.ScenarioParams(investments=[sim.Investment(label="Agrandissement", amount=30000, month=1)],
                           activities=[sim.NewActivity(label="Service", monthly_revenue=20000, margin_pct=50,
                                                       from_month=1, ramp_months=0)])
    r = sim.project(base, p, start)
    assert r["payback_month"] == 3
    sens = sim.sensitivity(base, sim.ScenarioParams(), start)
    assert sens[0]["lever"] == "price_pct" and sens[0]["plus"] == 120000


def test_simulation_api_and_scenarios(client, registered):
    _, _, h = registered
    _scenario(client, h)
    r = client.post("/api/v1/intelligence/simulation/run", headers=h, json={"price_pct": 5, "horizon": 6})
    assert r.status_code == 200, r.text
    assert len(r.json()["months"]) == 6
    assert client.post("/api/v1/intelligence/simulation/run", headers=h, json={"horizon": 99}).status_code == 422
    s = client.post("/api/v1/intelligence/simulation/scenarios", headers=h,
                    json={"name": "Hausse 5 %", "params": {"price_pct": 5}}).json()
    assert [x["name"] for x in client.get("/api/v1/intelligence/simulation/scenarios", headers=h).json()] == ["Hausse 5 %"]
    assert client.delete(f"/api/v1/intelligence/simulation/scenarios/{s['id']}", headers=h).status_code == 204


def test_custom_models(client, registered):
    _, _, h = registered
    med, _ = _scenario(client, h)
    m = client.get("/api/v1/intelligence/models", headers=h).json()
    assert m["settings"]["customized"] is False and len(m["profiles"]) == 3
    bad = {"service_level": 0.93}
    assert client.put("/api/v1/intelligence/models/settings", headers=h, json=bad).status_code == 422
    body = {"profile": "reactif", "service_level": 0.98, "review_days": 21,
            "excluded_periods": [{"label": "Grève", "from": "2026-10-01", "to": "2026-10-03"}]}
    ev = client.post("/api/v1/intelligence/models/evaluate", headers=h, json=body).json()
    assert set(ev) == {"current", "proposed", "standard"}
    r = client.put("/api/v1/intelligence/models/settings", headers=h, json=body)
    assert r.status_code == 200 and r.json()["customized"] and r.json()["review_days"] == 21
    # Réglage d'article : débit manuel puis coefficient
    ov = {"item_type": "medication", "item_id": med["id"], "method": "manuel", "manual_daily": 5}
    assert client.put("/api/v1/intelligence/models/overrides", headers=h, json=ov).status_code == 200
    d = client.get(f"/api/v1/ai/forecast/medication/{med['id']}", headers=h).json()
    assert d["item"]["avg_daily"] == 5 and d["item"]["method"] == "manuel"
    ov |= {"multiplier": 2}
    client.put("/api/v1/intelligence/models/overrides", headers=h, json=ov)
    assert client.get(f"/api/v1/ai/forecast/medication/{med['id']}", headers=h).json()["item"]["avg_daily"] == 10
    assert len(client.get("/api/v1/intelligence/models", headers=h).json()["overrides"]) == 1
    assert client.delete(f"/api/v1/intelligence/models/overrides/medication/{med['id']}", headers=h).status_code == 204
    assert client.put("/api/v1/intelligence/models/overrides", headers=h,
                      json={"item_type": "medication", "item_id": med["id"], "method": "manuel"}).status_code == 422
    hc = _cashier(client, h)
    assert client.put("/api/v1/intelligence/models/settings", headers=hc, json={}).status_code == 403
