"""Conformité : liste DPM/MT + ajouts locaux journalisés, pas de déclassement, registre, contrôles."""
from datetime import date, timedelta

from sqlalchemy import text

from tests.test_cash_finance import _cashier
from tests.test_sales_dispensing import _setup


def test_reference_list_and_local_additions(client, registered, registered_other):
    _, _, h = registered
    subs = client.get("/api/v1/compliance/substances", headers=h).json()
    names = {s["name"]: s for s in subs}
    assert names["Morphine"]["source"] == "dpm_mt" and names["Morphine"]["to_verify"] is True
    assert names["Diazépam"]["category"] == "psychotrope"

    # Une substance DPM/MT ne peut pas être retirée
    r = client.post(f"/api/v1/compliance/substances/{names['Morphine']['id']}/deactivate", headers=h,
                    json={"reason": "essai"})
    assert r.status_code == 409 and "déclassement" in r.json()["detail"]

    # Ajout local journalisé, puis retrait avec motif
    r = client.post("/api/v1/compliance/substances", headers=h, json={
        "name": "Tramadol", "category": "autre", "reason": "Décision du pharmacien titulaire : abus constatés",
    })
    assert r.status_code == 201, r.text
    tram = r.json()
    assert tram["source"] == "local"
    assert client.post("/api/v1/compliance/substances", headers=h, json={
        "name": "tramadol", "category": "autre", "reason": "doublon"}).status_code == 409
    r = client.post(f"/api/v1/compliance/substances/{tram['id']}/deactivate", headers=h, json={"reason": "Erreur de saisie"})
    assert r.status_code == 200 and r.json()["is_active"] is False

    # Attestation de la liste officielle
    r = client.post("/api/v1/compliance/substances/confirm-reference", headers=h,
                    json={"reason": "Liste DPM/MT consultée le 15/12/2026"})
    assert r.json()["confirmed"] == 17

    actions = [e["action"] for e in client.get("/api/v1/compliance/events", headers=h).json()]
    assert actions[:4] == ["confirm_reference", "deactivate", "add", "seed"]

    # Journal immuable, même pour le propriétaire de la base
    import pytest

    from app.core.db import engine
    with pytest.raises(Exception), engine.begin() as conn:
        conn.execute(text("DELETE FROM controlled_substance_events"))
    with pytest.raises(Exception), engine.begin() as conn:
        conn.execute(text("UPDATE controlled_substances SET is_active = false WHERE source = 'dpm_mt'"))

    # Un caissier ne modifie pas la liste ; l'autre pharmacie a sa propre liste
    hc = _cashier(client, h)
    assert client.post("/api/v1/compliance/substances", headers=hc, json={
        "name": "Kétamine", "category": "autre", "reason": "test"}).status_code == 403
    _, _, h2 = registered_other
    other = {s["name"]: s for s in client.get("/api/v1/compliance/substances", headers=h2).json()}
    assert "Tramadol" not in other and other["Morphine"]["to_verify"] is True


def test_auto_flag_and_no_declassification(client, registered):
    _, _, h = registered
    # DCI listée → réglementé d'office à la création
    r = client.post("/api/v1/medications", headers=h, json={"code": "DZP", "name": "Valium 5 mg", "dci": "diazepam"})
    med = r.json()
    assert med["is_controlled"] is True and med["requires_prescription"] is True
    r = client.patch(f"/api/v1/medications/{med['id']}", headers=h, json={"is_controlled": False})
    assert r.status_code == 409 and "Diazépam" in r.json()["detail"]
    acts = [e["action"] for e in client.get("/api/v1/compliance/events", headers=h).json()]
    assert "unflag_refused" in acts and "flag_medication" in acts

    # Un médicament non listé peut, lui, être déclassé
    r = client.post("/api/v1/medications", headers=h, json={"code": "X", "name": "Sirop X", "is_controlled": True})
    assert client.patch(f"/api/v1/medications/{r.json()['id']}", headers=h,
                        json={"is_controlled": False}).status_code == 200


def test_register_balance_adjustment_and_checks(client, registered):
    _, _, h = registered
    med, wh, (late, soon), _ = _setup(client, h, controlled=True)   # 13 en stock, 2 entrées au registre
    [b] = [x for x in client.get("/api/v1/compliance/register/balances", headers=h).json()
           if x["medication_id"] == med["id"]]
    assert b["register_balance"] == 13 and b["stock"] == 13 and b["gap"] == 0

    # Un médicament contenant de la morphine, créé avant marquage (simulé en base), est signalé
    from app.core.db import engine
    r = client.post("/api/v1/medications", headers=h, json={"code": "MOR", "name": "Morphine 10 mg"})
    with engine.begin() as conn:
        conn.execute(text("UPDATE medications SET is_controlled = false WHERE id = :id"), {"id": r.json()["id"]})
    checks = client.get("/api/v1/compliance/checks", headers=h).json()
    f = {x["code"]: x for x in checks["findings"]}
    assert f["unflagged_controlled"]["count"] == 1
    assert f["register_gap"]["count"] == 0
    assert 0 < checks["score"] < 100
    assert client.post(f"/api/v1/compliance/medications/{r.json()['id']}/flag", headers=h).status_code == 200
    assert {x["code"]: x for x in client.get("/api/v1/compliance/checks", headers=h).json()["findings"]}[
        "unflagged_controlled"]["count"] == 0

    # Stock modifié sans passer par le registre → écart détecté, puis régularisation avec témoin
    with engine.begin() as conn:
        conn.execute(text("UPDATE stock_items SET quantity = quantity - 1 WHERE batch_id = :b"), {"b": soon["id"]})
    gap = {x["code"]: x for x in client.get("/api/v1/compliance/checks", headers=h).json()["findings"]}["register_gap"]
    assert gap["count"] == 1
    hc = _cashier(client, h)
    me = client.get("/api/v1/auth/me", headers=hc).json()
    adj = {"medication_id": med["id"], "batch_id": soon["id"], "direction": "out", "quantity": 1,
           "reason": "Comprimé cassé, détruit", "witness_id": me["id"]}
    r = client.post("/api/v1/compliance/register/adjustments", headers=h, json=adj)
    assert r.status_code == 201, r.text
    me_admin = client.get("/api/v1/auth/me", headers=h).json()
    r = client.post("/api/v1/compliance/register/adjustments", headers=h, json={**adj, "witness_id": me_admin["id"]})
    assert r.status_code == 409   # témoin = opérateur
    gap = {x["code"]: x for x in client.get("/api/v1/compliance/checks", headers=h).json()["findings"]}["register_gap"]
    assert gap["count"] == 0

    # Export CSV du registre (inspection DPM/MT)
    today = date.today().isoformat()
    r = client.get("/api/v1/compliance/register/export", headers=h,
                   params={"from": (date.today() - timedelta(days=1)).isoformat(), "to": today})
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    lines = r.text.lstrip("﻿").strip().splitlines()
    assert lines[0].startswith("Date;Médicament;DCI;Lot;Entrée;Sortie;Solde")
    assert lines[-1].split(";")[6] == "12" and "Caissière Jean" in lines[-1]
