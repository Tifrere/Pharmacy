"""Caisse & Finance : session de caisse, ventes liées, mouvements, clôture avec écart, dépenses, synthèse."""

from app.services.pricing_service import local_today
from tests.test_sales_dispensing import _setup


def _cashier(client, h):
    r = client.post("/api/v1/auth/invite", headers=h, json={
        "email": "caisse@example.com", "full_name": "Caissière Jean", "roles": ["cashier"],
    })
    r = client.post("/api/v1/auth/accept-invite", json={"token": r.json()["token"], "password": "StrongPass1!"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_cash_session_full_cycle(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)          # prix public 250 HTG, coût 120
    hc = _cashier(client, h)

    [reg] = client.get("/api/v1/cash/registers", headers=hc).json()   # caisse par défaut créée
    r = client.post("/api/v1/cash/sessions", headers=hc,
                    json={"register_id": reg["id"], "warehouse_id": wh["id"], "opening_float": 2000})
    assert r.status_code == 201, r.text
    sess = r.json()
    assert sess["opened_by_name"] == "Caissière Jean"
    # Pas deux sessions ouvertes sur la même caisse
    r = client.post("/api/v1/cash/sessions", headers=hc, json={"register_id": reg["id"], "opening_float": 0})
    assert r.status_code == 409

    def sell(qty, payments):
        r = client.post("/api/v1/pos/sales", headers=hc, json={
            "warehouse_id": wh["id"], "cash_session_id": sess["id"],
            "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": qty}],
            "payments": payments,
        })
        assert r.status_code == 201, r.text
        return r.json()

    sell(2, [{"method": "cash", "amount": 500}])
    sell(1, [{"method": "mobile", "amount": 250, "reference": "MONCASH-123"}])
    voided = sell(1, [{"method": "cash", "amount": 250}])
    assert client.post(f"/api/v1/pos/sales/{voided['id']}/void", headers=h).status_code == 200

    r = client.post(f"/api/v1/cash/sessions/{sess['id']}/movements", headers=hc,
                    json={"direction": "out", "amount": 300, "reason": "Dépôt banque"})
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/cash/sessions/{sess['id']}/movements", headers=hc,
                    json={"direction": "out", "amount": 999999, "reason": "Trop"})
    assert r.status_code == 409

    s = client.get(f"/api/v1/cash/sessions/{sess['id']}", headers=hc).json()["summary"]
    assert s["sales_count"] == 2 and s["voided_count"] == 1
    assert s["sales_total"] == 750.0
    assert {p["method"]: p["amount"] for p in s["payments"]} == {"cash": 500.0, "mobile": 250.0}
    assert s["expected_cash"] == 2000 + 500 - 300

    # Écart non justifié refusé, puis clôture avec justification
    r = client.post(f"/api/v1/cash/sessions/{sess['id']}/close", headers=hc, json={"counted_cash": 2150})
    assert r.status_code == 409 and "justification" in r.json()["detail"]
    r = client.post(f"/api/v1/cash/sessions/{sess['id']}/close", headers=hc,
                    json={"counted_cash": 2150, "notes": "Monnaie rendue en trop"})
    assert r.status_code == 200, r.text
    closed = r.json()
    assert closed["status"] == "closed" and closed["difference"] == -50.0 and closed["expected_cash"] == 2200.0

    # Vente impossible sur une session clôturée
    r = client.post("/api/v1/pos/sales", headers=hc, json={
        "warehouse_id": wh["id"], "cash_session_id": sess["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 1}],
    })
    assert r.status_code == 409

    # Le caissier n'a pas accès à la finance
    assert client.get("/api/v1/finance/summary", headers=hc).status_code == 403


def test_expenses_and_period_summary(client, registered, registered_other):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)
    [reg] = client.get("/api/v1/cash/registers", headers=h).json()
    sess = client.post("/api/v1/cash/sessions", headers=h,
                       json={"register_id": reg["id"], "opening_float": 1000}).json()
    client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"], "cash_session_id": sess["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 4}],
        "payments": [{"method": "cash", "amount": 1000}],
    })
    today = local_today().isoformat()

    # Dépense payée en espèces depuis la caisse → sortie de caisse liée
    r = client.post("/api/v1/finance/expenses", headers=h, json={
        "expense_date": today, "category": "carburant", "description": "Gazoline génératrice",
        "amount": 400, "payment_method": "cash", "cash_session_id": sess["id"],
    })
    assert r.status_code == 201, r.text
    fuel = r.json()
    r = client.post("/api/v1/finance/expenses", headers=h, json={
        "expense_date": today, "category": "loyer", "description": "Loyer décembre",
        "amount": 100, "payment_method": "bank",
    })
    assert r.status_code == 201
    assert client.post("/api/v1/finance/expenses", headers=h, json={
        "expense_date": today, "category": "inconnue", "description": "x y", "amount": 1, "payment_method": "bank",
    }).status_code == 422

    mv = client.get(f"/api/v1/cash/sessions/{sess['id']}/movements", headers=h).json()
    assert [(m["direction"], m["amount"], m["expense_id"]) for m in mv] == [("out", 400.0, fuel["id"])]
    assert client.get(f"/api/v1/cash/sessions/{sess['id']}", headers=h).json()["summary"]["expected_cash"] == 1600.0

    k = client.get("/api/v1/finance/summary", headers=h, params={"from": today, "to": today}).json()
    kp = k["kpis"]
    assert kp["revenue"] == 1000.0
    assert kp["cost_of_goods"] == 480.0             # 4 x 120 (FEFO)
    assert kp["gross_margin"] == 520.0
    assert kp["expenses"] == 500.0
    assert kp["net_result"] == 20.0
    assert {c["category"]: c["amount"] for c in k["expenses_by_category"]} == {"energie": 400.0, "location": 100.0}   # anciens codes convertis (module Dépenses)
    assert k["cash_sessions"]["open"] == 1
    assert k["daily"][-1] == {"date": today, "revenue": 1000.0, "gross_margin": 520.0, "expenses": 500.0}

    # Suppression : la sortie de caisse liée disparaît
    assert client.delete(f"/api/v1/finance/expenses/{fuel['id']}", headers=h).status_code == 204
    assert client.get(f"/api/v1/cash/sessions/{sess['id']}/movements", headers=h).json() == []
    assert client.get("/api/v1/finance/expenses", headers=h).json()["total"] == 1

    # Isolation : l'autre pharmacie ne voit rien
    _, _, h2 = registered_other
    assert client.get("/api/v1/finance/expenses", headers=h2).json()["total"] == 0
    assert client.get("/api/v1/cash/sessions/current", headers=h2).json() == []
    assert client.get("/api/v1/finance/summary", headers=h2).json()["kpis"]["revenue"] == 0


def test_till_catalog(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)   # AMOX500, sur ordonnance, 13 en stock, 250 HTG
    client.patch(f"/api/v1/medications/{med['id']}", headers=h, json={"barcode": "6001234567890"})
    r = client.get("/api/v1/pos/catalog", headers=h, params={"q": "amoxi", "warehouse_id": wh["id"]})
    assert r.status_code == 200, r.text
    [it] = r.json()
    assert it["unit_price"] == 250.0 and it["available"] == 13.0 and it["requires_prescription"] is True
    [by_code] = client.get("/api/v1/pos/catalog", headers=h, params={"q": "6001234567890"}).json()
    assert by_code["exact_barcode"] is True
