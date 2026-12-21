"""Module Dépenses et charges d'exploitation : saisie, validation, paiements, récurrences, budgets,
analyses, compte de résultat, rapports R24-R38, alertes, isolation."""
from datetime import date, timedelta

from tests.conftest import *  # noqa
from tests.test_reports_extra import MAGIC

EXP_REPORTS = ["expenses_daily", "expenses_weekly", "expenses_monthly", "expenses_yearly", "expenses_by_category",
               "expenses_by_payee", "expenses_by_site", "expenses_fixed_variable", "expenses_paid_unpaid",
               "expenses_schedule", "expenses_by_method", "expenses_budget", "expenses_recurring",
               "expenses_forecast", "income_statement"]


def _user(client, h, role, email):
    r = client.post("/api/v1/auth/invite", headers=h, json={"email": email, "full_name": role.title(), "roles": [role]})
    r = client.post("/api/v1/auth/accept-invite", json={"token": r.json()["token"], "password": "StrongPass1!"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _exp(client, h, **kw):
    body = {"expense_date": date.today().isoformat(), "category": "energie", "description": "Carburant génératrice",
            "amount": 5000} | kw
    r = client.post("/api/v1/expenses", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_categories_are_seeded_and_customisable(client, registered):
    _, _, h = registered
    meta = client.get("/api/v1/expenses/meta", headers=h).json()
    codes = [c["code"] for c in meta["categories"]]
    assert len(codes) == 15 and codes[0] == "personnel" and "numerique" in codes
    energie = next(c for c in meta["categories"] if c["code"] == "energie")
    assert {s["name"] for s in energie["subcategories"]} >= {"Électricité", "Carburant", "Génératrice"}
    # Catégorie et sous-catégorie propres à la pharmacie
    r = client.post("/api/v1/expenses/categories", headers=h, json={"name": "Laboratoire", "nature": "fixed"})
    assert r.status_code == 201 and r.json()["code"] == "laboratoire"
    r = client.post("/api/v1/expenses/categories", headers=h,
                    json={"name": "Réactifs", "parent_id": r.json()["id"]})
    assert r.status_code == 201 and r.json()["code"] == "laboratoire.reactifs" and r.json()["nature"] == "fixed"
    # Désactivation : la catégorie disparaît des listes de saisie
    client.patch(f"/api/v1/expenses/categories/{energie['id']}", headers=h, json={"is_active": False})
    assert "energie" not in [c["code"] for c in client.get("/api/v1/expenses/categories", headers=h).json()]
    assert "energie" in [c["code"] for c in client.get("/api/v1/expenses/categories?all=1", headers=h).json()]


def test_approval_partial_payments_and_cash(client, registered):
    _, _, h = registered
    hp = _user(client, h, "pharmacist", "pharma@example.com")
    assert client.put("/api/v1/expenses/settings", headers=h,
                      json={"approval_threshold": 10000, "self_approval": True, "budget_alert_pct": 90}).status_code == 200
    payee = client.post("/api/v1/expenses/payees", headers=hp, json={"name": "Propriétaire du local",
                                                                     "kind": "person"}).json()
    # Sous le seuil : validée directement ; au-dessus, saisie par le pharmacien : à valider
    small = _exp(client, hp, amount=2000)
    assert small["status"] == "validated" and small["number"].startswith(f"DEP-{date.today().year}-")
    rent = _exp(client, hp, category="location", description="Loyer décembre", amount=80000, payee_id=payee["id"],
                due_date=(date.today() + timedelta(days=5)).isoformat())
    assert rent["status"] == "pending" and rent["nature"] == "fixed"
    # Pas de paiement avant validation, pas de validation par le pharmacien
    r = client.post(f"/api/v1/expenses/{rent['id']}/payments", headers=h,
                    json={"amount": 1000, "method": "bank", "source": "bank"})
    assert r.status_code == 409
    assert client.post(f"/api/v1/expenses/{rent['id']}/approve", headers=hp).status_code == 403
    # Rejet puis nouvelle soumission puis validation par l'admin
    r = client.post(f"/api/v1/expenses/{rent['id']}/reject", headers=h, json={"reason": "Joindre le bail"})
    assert r.json()["status"] == "draft" and r.json()["rejection_reason"] == "Joindre le bail"
    assert client.post(f"/api/v1/expenses/{rent['id']}/submit", headers=hp).json()["status"] == "pending"
    r = client.post(f"/api/v1/expenses/{rent['id']}/approve", headers=h)
    assert r.json()["status"] == "validated" and r.json()["approved_by"] == "Admin Test"
    # Montant figé après validation
    assert client.patch(f"/api/v1/expenses/{rent['id']}", headers=h, json={"amount": 1}).status_code == 409
    # Paiements partiels et multiples
    r = client.post(f"/api/v1/expenses/{rent['id']}/payments", headers=h,
                    json={"amount": 50000, "method": "bank", "source": "bank", "source_label": "Unibank"})
    assert r.json()["status"] == "partial" and r.json()["remaining"] == 30000
    r = client.post(f"/api/v1/expenses/{rent['id']}/payments", headers=h,
                    json={"amount": 40000, "method": "bank", "source": "bank"})
    assert r.status_code == 409 and "reste à payer" in r.json()["detail"]
    # Paiement depuis une caisse ouverte : sortie d'espèces liée
    [reg] = client.get("/api/v1/cash/registers", headers=h).json()
    sess = client.post("/api/v1/cash/sessions", headers=h, json={"register_id": reg["id"], "opening_float": 50000}).json()
    r = client.post(f"/api/v1/expenses/{rent['id']}/payments", headers=h,
                    json={"amount": 30000, "method": "cash", "source": "cash_register", "cash_session_id": sess["id"]})
    d = r.json()
    assert d["status"] == "paid" and len(d["payments"]) == 2 and d["payments"][1]["from_cash"]
    cur = client.get("/api/v1/cash/sessions/current", headers=h).json()[0]
    assert cur["summary"]["expected_cash"] == 20000
    # Suppression du dernier paiement (droit de validation) : espèces rendues à la caisse
    r = client.delete(f"/api/v1/expenses/{rent['id']}/payments/{d['payments'][1]['id']}", headers=h)
    assert r.json()["status"] == "partial"
    assert client.get("/api/v1/cash/sessions/current", headers=h).json()[0]["summary"]["expected_cash"] == 50000
    # Annulation impossible tant qu'il reste un paiement ; historique tracé
    assert client.post(f"/api/v1/expenses/{rent['id']}/cancel", headers=h, json={"reason": "Erreur"}).status_code == 409
    acts = [x["action"] for x in client.get(f"/api/v1/expenses/{rent['id']}", headers=h).json()["history"]]
    assert acts[:4] == ["expenses.create", "expenses.reject", "expenses.submit", "expenses.approve"]
    assert "expenses.payment.delete" in acts
    # Liste filtrée : impayées
    lst = client.get("/api/v1/expenses?unpaid=1", headers=h).json()
    assert {i["id"] for i in lst["items"]} == {rent["id"], small["id"]}


def test_currency_attachments_and_quick_finance_entry(client, registered):
    _, _, h = registered
    client.put("/api/v1/dashboard/exchange-rate", headers=h, json={"htg_per_usd": 132})
    usd = _exp(client, h, category="numerique", description="Abonnement logiciel", amount=50, currency="USD")
    assert usd["currency"] == "USD" and usd["exchange_rate"] > 0
    assert abs(usd["amount"] - 50 * usd["exchange_rate"]) < 0.01
    eur = client.post("/api/v1/expenses", headers=h, json={"expense_date": date.today().isoformat(),
                                                           "category": "autre", "description": "Salon", "amount": 10,
                                                           "currency": "EUR"})
    assert eur.status_code == 409 and "taux" in eur.json()["detail"]
    r = client.post(f"/api/v1/expenses/{usd['id']}/attachments", headers=h,
                    files={"file": ("facture.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 201 and r.json()["attachments"] == 1
    att = r.json()["attachment_list"][0]
    assert client.get(f"/api/v1/expenses/attachments/{att['id']}", headers=h).content == b"%PDF-1.4 test"
    r = client.post(f"/api/v1/expenses/{usd['id']}/attachments", headers=h,
                    files={"file": ("x.exe", b"MZ", "application/x-msdownload")})
    assert r.status_code == 409
    # Ancien formulaire de Finance : codes convertis, dépense payée d'un coup
    r = client.post("/api/v1/finance/expenses", headers=h, json={
        "expense_date": date.today().isoformat(), "category": "carburant", "description": "Gazoline",
        "amount": 1500, "payment_method": "cash"})
    assert r.status_code == 201 and r.json()["category"] == "energie" and r.json()["status"] == "paid"


def test_recurrences_budgets_dashboard_pnl(client, registered):
    _, _, h = registered
    meta = client.get("/api/v1/expenses/meta", headers=h).json()
    start = date.today().replace(day=1)
    prev = (start - timedelta(days=1)).replace(day=1)
    r = client.post("/api/v1/expenses/recurrences", headers=h, json={
        "description": "Loyer", "category": "location", "amount": 60000, "frequency": "monthly",
        "start_date": prev.isoformat(), "due_days": 5})
    assert r.status_code == 201 and r.json()["generated"] == 2          # mois dernier + ce mois-ci
    again = client.post("/api/v1/expenses/recurrences", headers=h, json={
        "description": "Gardiennage", "category": "securite", "amount": 8000, "frequency": "monthly",
        "start_date": (start + timedelta(days=40)).isoformat()})
    assert again.json()["generated"] == 0
    lst = client.get("/api/v1/expenses?category=location", headers=h).json()
    assert lst["total"] == 2 and all(i["status"] == "validated" and i["recurrence_id"] for i in lst["items"])
    client.get("/api/v1/expenses", headers=h)                            # relancer la génération : pas de doublon
    assert client.get("/api/v1/expenses?category=location", headers=h).json()["total"] == 2
    recs = client.get("/api/v1/expenses/recurrences", headers=h).json()
    assert recs[0]["monthly_cost"] == 60000
    # Budget du mois : énergie dépassée
    sub = next(s for c in meta["categories"] if c["code"] == "energie" for s in c["subcategories"]
               if s["name"] == "Carburant")
    _exp(client, h, amount=12000, subcategory_id=sub["id"])
    assert client.put("/api/v1/expenses/budgets", headers=h, json={"year": start.year, "items": [
        {"category": "energie", "month": start.month, "amount": 10000},
        {"category": "location", "month": start.month, "amount": 60000}]}).status_code == 200
    d = client.get("/api/v1/expenses/dashboard", headers=h).json()
    k = d["kpis"]
    assert k["total"] == 72000 and k["budget"] == 70000 and k["fixed"] == 60000 and k["variable"] == 12000
    assert k["unpaid"] == 72000 and k["execution_pct"] == round(72000 / 70000 * 100, 1)
    en = next(c for c in d["by_category"] if c["category"] == "energie")
    assert en["pct_budget"] == 120.0 and en["label"] == "Énergie"
    assert len(d["monthly"]) == 12 and d["monthly"][-1]["actual"] == 72000
    assert any(i["kind"] == "budget" for i in d["insights"])
    p = d["pnl"]
    assert p["operating_expenses"] == 72000 and p["operating_result"] == p["gross_margin"] - 72000
    bva = client.get(f"/api/v1/expenses/budget-vs-actual?from={start}&to={start}", headers=h).json()
    assert bva["gap"] == 2000
    fc = client.get("/api/v1/expenses/forecast?months=3", headers=h).json()
    assert len(fc["months"]) == 3 and all(m["recurring"] >= 60000 for m in fc["months"])
    # Copie du budget sur l'année suivante (+10 %)
    r = client.post("/api/v1/expenses/budgets/copy", headers=h,
                    json={"from_year": start.year, "to_year": start.year + 1, "change_pct": 10})
    assert r.json()["lines"] == 2
    nb = client.get(f"/api/v1/expenses/budgets?year={start.year + 1}", headers=h).json()["items"]
    assert sorted(i["amount"] for i in nb) == [11000, 66000]
    # Alertes : budget dépassé
    client.post("/api/v1/alerts/evaluate", headers=h)
    alerts = client.get("/api/v1/alerts", headers=h).json()
    items = alerts["items"] if isinstance(alerts, dict) else alerts
    assert any(a["rule"] == "expense_budget" and "Énergie" in a["title"] for a in items)


def test_anomalies_detect_unusual_and_duplicates(client, registered):
    _, _, h = registered
    for i in range(5):
        _exp(client, h, amount=3000, description=f"Carburant {i}",
             expense_date=(date.today() - timedelta(days=100 + i * 7)).isoformat())
    big = _exp(client, h, amount=15000, description="Carburant groupe")
    _exp(client, h, amount=2500, description="Internet", category="telecom")
    _exp(client, h, amount=2500, description="Internet", category="telecom")
    an = client.get("/api/v1/expenses/anomalies", headers=h).json()
    codes = {(a["code"], a.get("expense_id")) for a in an}
    assert ("unusual_amount", big["id"]) in codes
    assert any(c == "duplicate" for c, _ in codes)


def test_expense_reports_all_formats_and_isolation(client, registered, registered_other):
    _, _, h = registered
    _, _, h2 = registered_other
    _exp(client, h, amount=4000)
    _exp(client, h, category="personnel", description="Salaires", amount=150000)
    cat = {r["code"]: r for r in client.get("/api/v1/reports", headers=h).json()["reports"]}
    assert all(c in cat and cat[c]["available"] and cat[c]["category"] == "expenses" for c in EXP_REPORTS)
    for code in EXP_REPORTS:
        for fmt, magic in MAGIC.items():
            r = client.post(f"/api/v1/reports/{code}/run", headers=h, json={"format": fmt, "params": {}})
            assert r.status_code == 201, (code, fmt, r.text)
            dl = client.get(f"/api/v1/reports/executions/{r.json()['id']}/download", headers=h)
            assert dl.content.startswith(magic), (code, fmt)
    res = client.post("/api/v1/reports/expenses_monthly/preview", headers=h, json={"params": {}}).json()["result"]
    assert {k["label"]: k["value"] for k in res["kpis"]}["Dépenses"] == 154000
    # Une autre pharmacie ne voit rien
    assert client.get("/api/v1/expenses", headers=h2).json()["total"] == 0
    res = client.post("/api/v1/reports/expenses_monthly/preview", headers=h2, json={"params": {}}).json()["result"]
    assert {k["label"]: k["value"] for k in res["kpis"]}["Dépenses"] == 0
    # Caissier : pas d'accès au module
    hc = _user(client, h, "cashier", "c@example.com")
    assert client.get("/api/v1/expenses", headers=hc).status_code == 403
