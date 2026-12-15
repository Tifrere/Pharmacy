"""Pharmacy AI : réapprovisionnement, péremption, anomalies, bons de commande brouillons, copilote."""
from datetime import date, timedelta
from types import SimpleNamespace

from app.core.config import settings
from app.services.ai import whatsapp_assistant
from tests.conftest import *  # noqa
from tests.test_cash_finance import _cashier
from tests.test_sales_dispensing import _setup
from tests.test_whatsapp import _FakeClient, _resp


def _scenario(client, h):
    med, wh, lots, _ = _setup(client, h)           # Amoxicilline : 13 en stock, coût 120, prix 250
    for _ in range(3):                             # 9 boîtes vendues → reste 4
        r = client.post("/api/v1/pos/sales", headers=h, json={
            "warehouse_id": wh["id"], "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 3}]})
        assert r.status_code == 201, r.text
    # Produit qui ne se vend pas, lot proche de la péremption, prix sous le coût
    prod = client.post("/api/v1/products", headers=h, json={"sku": "CREME", "name": "Crème solaire"}).json()
    b = client.post("/api/v1/batches", headers=h, json={
        "item_type": "product", "item_id": prod["id"], "lot_number": "CR-1",
        "expiry_date": (date.today() + timedelta(days=20)).isoformat(), "unit_cost": 300}).json()
    z = client.post(f"/api/v1/warehouses/{wh['id']}/zones", headers=h,
                    json={"code": "Z2", "name": "Z2", "warehouse_id": wh["id"]}).json()
    location_id = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                              json={"code": "B1", "name": "B1", "zone_id": z["id"]}).json()["id"]
    r = client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": location_id, "item_type": "product", "item_id": prod["id"],
        "batch_id": b["id"], "movement_type": "in", "quantity": 50})
    assert r.status_code in (200, 201), r.text
    pl = client.get("/api/v1/pricing/price-lists", headers=h).json()[0]
    client.post(f"/api/v1/pricing/price-lists/{pl['id']}/items", headers=h,
                json={"item_type": "product", "item_id": prod["id"], "price": 250})
    return med, prod


def test_insights_and_draft_orders(client, registered):
    _, _, h = registered
    med, prod = _scenario(client, h)
    s = client.get("/api/v1/ai/insights", headers=h).json()

    [amox] = [r for r in s["reorder"] if r["item_id"] == med["id"]]
    assert amox["stock"] == 4 and amox["suggested_qty"] >= 1 and amox["supplier_id"] is None
    [risk] = [r for r in s["expiry"] if r["item_id"] == prod["id"]]
    assert risk["at_risk_qty"] == 50 and risk["at_risk_value"] == 15000 and not risk["expired"]
    below = next(a for a in s["anomalies"] if a["code"] == "price_below_cost")
    assert any("Crème solaire" in i["label"] for i in below["items"])

    # Sans fournisseur : aucun bon créé
    r = client.post("/api/v1/ai/reorder/draft-orders", headers=h, json={"lines": [
        {"item_type": "medication", "item_id": med["id"], "quantity": amox["suggested_qty"]}]})
    assert r.status_code == 409
    sup = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste Nord", "lead_time_days": 10}).json()
    client.patch(f"/api/v1/medications/{med['id']}", headers=h, json={"default_supplier_id": sup["id"]})
    s = client.get("/api/v1/ai/insights", headers=h).json()
    [amox] = [r for r in s["reorder"] if r["item_id"] == med["id"]]
    assert amox["supplier_name"] == "Grossiste Nord" and amox["lead_time_days"] == 10
    r = client.post("/api/v1/ai/reorder/draft-orders", headers=h, json={"lines": [
        {"item_type": "medication", "item_id": med["id"], "quantity": amox["suggested_qty"]}]})
    assert r.status_code == 201, r.text
    po_id = r.json()["orders"][0]["id"]
    po = next(p for p in client.get("/api/v1/purchase-orders", headers=h).json()["items"] if p["id"] == po_id)
    assert po["status"] == "draft"                      # rien n'est envoyé sans l'équipe
    # La quantité en commande est prise en compte
    s = client.get("/api/v1/ai/insights", headers=h).json()
    assert all(r["item_id"] != med["id"] for r in s["reorder"])

    # Un caissier n'a pas accès à Pharmacy AI
    hc = _cashier(client, h)
    assert client.get("/api/v1/ai/insights", headers=hc).status_code == 403


def test_copilot_demo_and_claude(client, registered, monkeypatch):
    _, _, h = registered
    med, _ = _scenario(client, h)
    def ask(q):
        return client.post("/api/v1/ai/copilot", headers=h, json={"messages": [{"role": "user", "content": q}]})
    r = ask("Que dois-je commander cette semaine ?").json()
    assert r["engine"] == "demo" and "Amoxicilline" in r["reply"]
    assert "Crème solaire" in ask("Quels lots risquent de périmer ?").json()["reply"]
    assert "pharmacien" in ask("Par quoi remplacer l'amoxicilline ?").json()["reply"]

    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    fake = _FakeClient([
        _resp("tool_use", SimpleNamespace(type="tool_use", id="c1", name="get_reorder_suggestions", input={"limit": 5})),
        _resp("end_turn", SimpleNamespace(type="text", text="Commandez l'amoxicilline en priorité.")),
    ])
    monkeypatch.setattr(whatsapp_assistant, "_client", fake)
    r = client.post("/api/v1/ai/copilot", headers=h, json={"messages": [
        {"role": "user", "content": "Bonjour"}, {"role": "assistant", "content": "Bonjour !"},
        {"role": "user", "content": "Que commander ?"}]}).json()
    assert r == {"reply": "Commandez l'amoxicilline en priorité.", "engine": "claude",
                 "model": "claude-opus-5-5", "tools": ["get_reorder_suggestions"]}
    sent = fake.calls[1]["messages"][-1]["content"][0]
    assert sent["tool_use_id"] == "c1" and "Amoxicilline" in sent["content"]
    assert all(t["strict"] for t in fake.calls[0]["tools"])
