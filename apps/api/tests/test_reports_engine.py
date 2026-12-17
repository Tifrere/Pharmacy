"""Moteur de rapports : catalogue, droits, exécution, formats, historique, isolation."""
import csv
import io

from openpyxl import load_workbook

from app.services.pricing_service import local_today
from tests.conftest import *  # noqa
from tests.test_cash_finance import _cashier
from tests.test_sales_dispensing import _setup


def _day_with_sales(client, h):
    """Une journée de caisse : 2 ventes payées, 1 annulée, une sortie d'espèces, clôture avec écart justifié."""
    med, wh, _, _ = _setup(client, h)            # prix 250, coût 120
    hc = _cashier(client, h)
    [reg] = client.get("/api/v1/cash/registers", headers=hc).json()
    sess = client.post("/api/v1/cash/sessions", headers=hc,
                       json={"register_id": reg["id"], "warehouse_id": wh["id"], "opening_float": 1000}).json()

    def sell(qty, payments):
        r = client.post("/api/v1/pos/sales", headers=hc, json={
            "warehouse_id": wh["id"], "cash_session_id": sess["id"],
            "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": qty}], "payments": payments})
        assert r.status_code == 201, r.text
        return r.json()

    sell(2, [{"method": "cash", "amount": 500}])
    sell(1, [{"method": "mobile", "amount": 250}])
    v = sell(1, [{"method": "cash", "amount": 250}])
    assert client.post(f"/api/v1/pos/sales/{v['id']}/void", headers=h).status_code == 200
    client.post(f"/api/v1/cash/sessions/{sess['id']}/movements", headers=hc,
                json={"direction": "out", "amount": 100, "reason": "Achat fournitures"})
    return med, wh, sess, hc


def test_catalog_and_rights(client, registered):
    _, _, h = registered
    cat = client.get("/api/v1/reports", headers=h).json()
    codes = {r["code"]: r for r in cat["reports"]}
    for code in ("daily_sales", "z_report", "executive_summary", "stock_valuation", "network_performance",
                 "stockouts", "expiring", "finance_period", "controlled_register", "ai_forecast", "audit_log"):
        assert codes[code]["available"] and codes[code]["allowed"], code
    assert not codes["procurement"]["available"]            # prévu, pas encore livré
    assert set(cat["categories"]) == {"operational", "management", "strategic", "compliance"}
    r = client.post("/api/v1/reports/procurement/run", headers=h, json={"format": "pdf"})
    assert r.status_code == 400
    assert client.post("/api/v1/reports/nope/run", headers=h, json={}).status_code == 404

    hc = _cashier(client, h)
    allowed = {r["code"] for r in client.get("/api/v1/reports", headers=hc).json()["reports"] if r["allowed"]}
    assert "z_report" in allowed and "daily_sales" in allowed
    assert "executive_summary" not in allowed
    assert client.post("/api/v1/reports/executive_summary/run", headers=hc, json={}).status_code == 403


def test_daily_sales_and_z_report(client, registered):
    _, _, h = registered
    _, wh, sess, hc = _day_with_sales(client, h)

    p = client.post("/api/v1/reports/daily_sales/preview", headers=h, json={"params": {}}).json()["result"]
    k = {x["label"]: x["value"] for x in p["kpis"]}
    assert k["Chiffre d'affaires TTC"] == 750 and k["Transactions"] == 2 and k["Panier moyen"] == 375
    assert k["Ventes annulées"] == 1
    sec = {s["title"]: s for s in p["sections"]}
    assert {r["method"]: r["amount"] for r in sec["Répartition par mode de paiement"]["rows"]} == {
        "Espèces": 500, "Mobile money (MonCash / NatCash)": 250}
    assert sec["Top 10 des articles vendus en caisse"]["rows"][0]["quantity"] == 3

    # Session ouverte : relevé X provisoire
    x = client.post("/api/v1/reports/z_report/preview", headers=hc,
                    json={"params": {"session_id": sess["id"]}}).json()["result"]
    assert x["title"].startswith("X de caisse")
    client.post(f"/api/v1/cash/sessions/{sess['id']}/close", headers=hc,
                json={"counted_cash": 1390, "notes": "Pièce perdue"})
    z = client.post("/api/v1/reports/z_report/preview", headers=hc, json={"params": {}}).json()["result"]
    assert z["title"] == "Z de caisse" and z["signatures"] == ["Caissier", "Superviseur"]
    zk = {x["label"]: x["value"] for x in z["kpis"]}
    assert zk["Espèces attendues"] == 1000 + 500 - 100 and zk["Écart de clôture"] == -10
    assert any("Pièce perdue" in n for n in z["notes"])

    # Exécution archivée puis téléchargée, dans chaque format
    for fmt, magic in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"\xef\xbb\xbf"), ("json", b"{")):
        r = client.post("/api/v1/reports/daily_sales/run", headers=hc, json={"format": fmt, "params": {}})
        assert r.status_code == 201, r.text
        e = r.json()
        assert e["status"] == "success" and e["file_name"].endswith(fmt) and e["created_by"] == "Caissière Jean"
        d = client.get(f"/api/v1/reports/executions/{e['id']}/download", headers=hc)
        assert d.status_code == 200 and d.content.startswith(magic)
        if fmt == "csv":
            rows = list(csv.reader(io.StringIO(d.content.decode("utf-8-sig")), delimiter=";"))
            assert rows[0][0] == "Canal" and len(rows) == 3          # détail des 2 tickets
        if fmt == "xlsx":
            wb = load_workbook(io.BytesIO(d.content))
            assert wb.sheetnames[0] == "Synthèse" and len(wb.sheetnames) == 7
    hist = client.get("/api/v1/reports/daily_sales/history", headers=hc).json()
    assert len(hist) == 4 and hist[0]["format"] == "json"
    # Le caissier ne voit pas les exécutions des rapports de direction
    client.post("/api/v1/reports/executive_summary/run", headers=h, json={"format": "pdf"})
    assert all(e["report_code"] != "executive_summary"
               for e in client.get("/api/v1/reports/executions", headers=hc).json())


def test_management_reports(client, registered, registered_other):
    _, _, h = registered
    _day_with_sales(client, h)

    v = client.post("/api/v1/reports/stock_valuation/preview", headers=h, json={"params": {}}).json()["result"]
    k = {x["label"]: x["value"] for x in v["kpis"]}
    assert k["Valeur du stock au coût"] > 0
    [wh_row] = v["sections"][0]["rows"]
    assert wh_row["value"] == k["Valeur du stock au coût"]
    # Stock à une date passée reconstitué à partir des mouvements : tout le stock est entré aujourd'hui
    from datetime import timedelta
    past = (local_today() - timedelta(days=1)).isoformat()
    vp = client.post("/api/v1/reports/stock_valuation/preview", headers=h,
                     json={"params": {"as_of": past}}).json()["result"]
    kp = {x["label"]: x["value"] for x in vp["kpis"]}
    assert k["Quantité totale"] > 0 and kp["Quantité totale"] == 0
    bad = client.post("/api/v1/reports/stock_valuation/preview", headers=h,
                      json={"params": {"as_of": "2999-01-01"}})
    assert bad.status_code == 400

    n = client.post("/api/v1/reports/network_performance/preview", headers=h, json={"params": {}}).json()["result"]
    assert n["sections"][0]["rows"][0]["revenue"] == 750

    e = client.post("/api/v1/reports/executive_summary/preview", headers=h, json={"params": {}}).json()["result"]
    ek = {x["label"]: x["value"] for x in e["kpis"]}
    assert ek["Chiffre d'affaires TTC"] == 750
    bad = client.post("/api/v1/reports/executive_summary/preview", headers=h,
                      json={"params": {"date_from": "2026-12-10", "date_to": "2026-12-01"}})
    assert bad.status_code == 400

    for code in ("stockouts", "expiring", "finance_period", "controlled_register", "ai_forecast", "audit_log",
                 "network_performance", "stock_valuation", "executive_summary"):
        r = client.post(f"/api/v1/reports/{code}/run", headers=h, json={"format": "pdf"})
        assert r.status_code == 201, (code, r.text)

    # Isolation : l'autre pharmacie ne voit ni l'historique ni les fichiers
    _, _, h2 = registered_other
    assert client.get("/api/v1/reports/executions", headers=h2).json() == []
    some = client.get("/api/v1/reports/executions", headers=h).json()[0]
    assert client.get(f"/api/v1/reports/executions/{some['id']}/download", headers=h2).status_code == 404
    r2 = client.post("/api/v1/reports/daily_sales/preview", headers=h2, json={"params": {}}).json()["result"]
    assert {x["label"]: x["value"] for x in r2["kpis"]}["Chiffre d'affaires TTC"] == 0
