"""Les 12 rapports ajoutés au catalogue : formats, contenus, paramètres, droits, isolation."""
from datetime import date

from tests.conftest import *  # noqa
from tests.test_cash_finance import _cashier
from tests.test_sales_dispensing import _setup

NEW = ["dispensing_daily", "whatsapp_daily", "procurement", "transfers", "inventory_discrepancies",
       "growth_trends", "pharmacovigilance", "safety_checks", "recall_impact", "disposals",
       "patient_data_export", "data_integrity"]
MAGIC = {"pdf": b"%PDF", "xlsx": b"PK", "csv": b"\xef\xbb\xbf", "json": b"{"}


def _kpis(result):
    return {k["label"]: k["value"] for k in result["kpis"]}


def _sections(result):
    return {s["title"]: s["rows"] for s in result["sections"]}


def _preview(client, h, code, **params):
    r = client.post(f"/api/v1/reports/{code}/preview", headers=h, json={"params": params})
    assert r.status_code == 200, (code, r.text)
    return r.json()["result"]


def _controlled_dispensing(client, h):
    """Médicament réglementé (2 lots en stock, inscrits au registre), ordonnance validée puis délivrée."""
    med, wh, lots, patient = _setup(client, h, controlled=True)
    rx = client.post("/api/v1/prescriptions", headers=h, json={
        "patient_id": patient["id"], "issued_date": date.today().isoformat(), "prescriber_name": "Dr Pierre",
        "lines": [{"medication_id": med["id"], "quantity_prescribed": 5}]}).json()
    assert client.post(f"/api/v1/prescriptions/{rx['id']}/validate", headers=h).status_code == 200
    r = client.post("/api/v1/dispensings", headers=h, json={"prescription_id": rx["id"], "warehouse_id": wh["id"]})
    assert r.status_code == 201, r.text
    return med, wh, lots, patient


def test_all_new_reports_run_in_every_format(client, registered):
    _, _, h = registered
    _, _, (late, soon), patient = _controlled_dispensing(client, h)
    cat = {r["code"]: r for r in client.get("/api/v1/reports", headers=h).json()["reports"]}
    assert all(r["available"] for r in cat.values())
    extra = {"recall_impact": {"batch_id": soon["id"]}, "patient_data_export": {"patient_id": patient["id"]}}
    for code in NEW:
        assert cat[code]["allowed"], code
        for fmt, magic in MAGIC.items():
            r = client.post(f"/api/v1/reports/{code}/run", headers=h,
                            json={"format": fmt, "params": extra.get(code, {})})
            assert r.status_code == 201, (code, fmt, r.text)
            d = client.get(f"/api/v1/reports/executions/{r.json()['id']}/download", headers=h)
            assert d.status_code == 200 and d.content.startswith(magic), (code, fmt)


def test_dispensing_recall_patient_and_integrity(client, registered, registered_other):
    _, _, h = registered
    med, wh, (late, soon), patient = _controlled_dispensing(client, h)

    d = _preview(client, h, "dispensing_daily")
    k = _kpis(d)
    assert k["Délivrances"] == 1 and k["Lignes réglementées"] == 2 and k["Ordonnances validées"] == 1
    rows = _sections(d)["Médicaments réglementés délivrés"]
    assert {r["lot"] for r in rows} == {"SOON", "LATE"} and rows[0]["patient"] == "M. J."

    rc = _preview(client, h, "recall_impact", batch_id=soon["id"])
    k = _kpis(rc)
    assert k["Quantité sortie (ventes + délivrances)"] == 3 and k["Patients à contacter"] == 1
    assert k["Stock restant à bloquer"] == 0
    assert _sections(rc)["Patients à contacter"][0]["patient"] == "Marie Joseph"
    assert _sections(rc)["Prescripteurs concernés"][0]["prescriber"] == "Dr Pierre"

    px = _preview(client, h, "patient_data_export", patient_id=patient["id"])
    assert _kpis(px)["Délivrances"] == 1 and _kpis(px)["Ordonnances"] == 1
    assert {r["value"] for r in _sections(px)["Identité"]} >= {"Joseph", "Marie"}

    integ = _preview(client, h, "data_integrity")
    checks = {c["check"]: c["result"] for c in _sections(integ)["Résultat des contrôles"]}
    assert checks["Immuabilité des registres"] == "OK"
    assert checks["Cloisonnement des données par pharmacie"] == "OK"
    assert checks["Soldes du registre des réglementés"] == "OK"
    assert checks["Délivrances réglementées inscrites au registre"] == "OK"
    assert _kpis(integ)["En anomalie"] == 0

    # Isolation : l'autre pharmacie ne trouve ni le lot ni le patient
    _, _, h2 = registered_other
    for code, params in (("recall_impact", {"batch_id": soon["id"]}),
                         ("patient_data_export", {"patient_id": patient["id"]})):
        r = client.post(f"/api/v1/reports/{code}/preview", headers=h2, json={"params": params})
        assert r.status_code == 400 and "introuvable" in r.json()["detail"]


def test_transfer_gap_adverse_event_and_safety(client, registered):
    _, _, h = registered
    med, wh, (late, soon), patient = _setup(client, h)
    wh2 = client.post("/api/v1/warehouses", headers=h, json={"code": "DEP", "name": "Dépôt"}).json()
    z = client.post(f"/api/v1/warehouses/{wh2['id']}/zones", headers=h,
                    json={"code": "Z", "name": "Z", "warehouse_id": wh2["id"]}).json()
    loc = client.post(f"/api/v1/warehouses/zones/{z['id']}/locations", headers=h,
                      json={"code": "A", "name": "A", "zone_id": z["id"]}).json()
    t = client.post("/api/v1/transfers", headers=h, json={
        "type": "inter_facility", "from_warehouse_id": wh["id"], "to_warehouse_id": wh2["id"],
        "lines": [{"item_type": "medication", "item_id": med["id"], "batch_id": late["id"], "quantity": 4}]}).json()
    assert client.post(f"/api/v1/transfers/{t['id']}/ship", headers=h).status_code == 200
    r = client.post(f"/api/v1/transfers/{t['id']}/receive", headers=h, json={
        "location_id": loc["id"], "lines": [{"line_id": t["lines"][0]["id"], "quantity_received": 3}]})
    assert r.status_code == 200, r.text
    tr = _preview(client, h, "transfers")
    assert _kpis(tr)["Écarts à la réception"] == 1
    [gap] = _sections(tr)["Écarts à la réception"]
    assert gap["gap"] == -1 and gap["value"] == -120

    r = client.post("/api/v1/pharmacovigilance/events", headers=h, json={
        "patient_id": patient["id"], "medication_id": med["id"], "batch_id": late["id"],
        "description": "Réaction cutanée sévère après la première prise", "severity": "severe"})
    assert r.status_code == 201, r.text
    pv = _preview(client, h, "pharmacovigilance")
    assert _kpis(pv)["Graves non transmises"] == 1
    assert _sections(pv)["Cas graves à transmettre"][0]["lot"] == "LATE"

    # Allergie non bloquante, passée outre par le pharmacien
    client.post("/api/v1/safety/allergies", headers=h, json={
        "patient_id": patient["id"], "allergen": "Amoxicilline", "severity": "moderate"})
    r = client.post("/api/v1/pos/sales", headers=h, json={
        "warehouse_id": wh["id"], "patient_id": patient["id"], "override_safety": True,
        "lines": [{"item_type": "medication", "item_id": med["id"], "quantity": 1}]})
    assert r.status_code == 201, r.text
    sc = _preview(client, h, "safety_checks")
    assert _kpis(sc)["Alertes"] == 1 and _kpis(sc)["Taux de passage outre"] == 100
    assert _sections(sc)["Journal des alertes"][0]["channel"] == "Vente POS"


def test_params_rights_and_scheduling(client, registered):
    _, _, h = registered
    cat = {r["code"]: r for r in client.get("/api/v1/reports", headers=h).json()["reports"]}
    assert cat["recall_impact"]["schedulable"] is False and cat["procurement"]["schedulable"] is True
    assert cat["recall_impact"]["params"][0]["kind"] == "batch"

    r = client.post("/api/v1/reports/recall_impact/preview", headers=h, json={"params": {}})
    assert r.status_code == 400 and "obligatoire" in r.json()["detail"]
    r = client.post("/api/v1/reports/patient_data_export/preview", headers=h, json={"params": {"patient_id": "x"}})
    assert r.status_code == 400 and "invalide" in r.json()["detail"]

    r = client.post("/api/v1/reports/schedules", headers=h, json={
        "report_code": "recall_impact", "frequency": "daily", "hour": 8, "emails": ["a@example.com"]})
    assert r.status_code == 400 and "à la demande" in r.json()["detail"]

    # Le caissier ne peut ni exporter les données d'un patient ni lancer un rappel de lot
    hc = _cashier(client, h)
    for code in ("patient_data_export", "recall_impact", "data_integrity"):
        assert client.post(f"/api/v1/reports/{code}/run", headers=hc, json={"format": "pdf"}).status_code == 403
