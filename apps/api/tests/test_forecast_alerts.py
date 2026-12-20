"""Prévision de la demande (modèle statistique) et alertes intelligentes."""
import math
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.models.alert import Alert, AlertNotification
from app.services import notify
from app.services.ai import forecast as F
from tests.conftest import *  # noqa
from tests.conftest import TestSession
from tests.test_cash_finance import _cashier
from tests.test_pharmacy_ai import _scenario
from tests.test_tenant_isolation import _register

END = date(2026, 11, 29)          # un dimanche


def _hist(days, f):
    return {END - timedelta(days=k): float(f(END - timedelta(days=k))) for k in range(days)}


# ---------------------------------------------------------------- modèle

def test_weekly_pattern_is_learned():
    # 10/jour en semaine, 30 le samedi, 0 le dimanche, pendant 20 semaines
    h = _hist(140, lambda d: 30 if d.weekday() == 5 else 0 if d.weekday() == 6 else 10)
    fc = F.item_forecast(h, END)
    assert fc["method"] == "tendance_hebdo"
    week = fc["daily"][:7]                        # lundi → dimanche
    assert abs(sum(week) - 80) < 4
    assert week[5] > 2.5 * week[0] and week[6] < 1
    assert fc["reliability"] == "bonne" and fc["wape"] < 0.1
    assert all(lo <= f <= up for lo, f, up in zip(fc["lower"], fc["daily"], fc["upper"], strict=True))


def test_trend_is_followed():
    h = _hist(140, lambda d: 5 + 0.1 * (140 - (END - d).days))   # de 5 à 19 par jour
    fc = F.item_forecast(h, END)
    assert fc["trend_pct"] > 0
    assert fc["avg_daily"] > 16                     # au-dessus de la moyenne des 8 dernières semaines
    flat = F.item_forecast(_hist(140, lambda d: 10), END)
    assert abs(flat["avg_daily"] - 10) < 0.5 and abs(flat["trend_pct"]) < 2


def test_intermittent_uses_croston():
    h = _hist(180, lambda d: 4 if (END - d).days % 10 == 0 else 0)  # 4 unités tous les 10 jours
    fc = F.item_forecast(h, END)
    assert fc["method"] == "intermittent"
    assert 0.3 < fc["avg_daily"] < 0.45             # ≈ 0,4/jour (SBA légèrement en dessous)


def test_annual_season_needs_a_year():
    # Pic de décembre (x3) l'an dernier ; prévision pour décembre
    def f(d):
        return 30 if d.month == 12 else 10
    long = F.item_forecast(_hist(420, f), END)
    short = F.item_forecast(_hist(200, f), END)
    assert long["method"] == "saisonnier" and long["annual"] > 1.4
    assert short["method"] == "tendance_hebdo" and short["annual"] == 1.0
    assert long["avg_daily"] > short["avg_daily"] * 1.4


def test_short_history_and_need():
    fc = F.item_forecast(_hist(20, lambda d: 7), END)
    assert fc["reliability"] == "données insuffisantes"
    need, safety = F.lead_time_need(fc, 10)
    assert math.isclose(need, sum(fc["daily"][:10]))
    assert abs(fc["avg_daily"] - 7) < 0.5           # pas de zéros inventés avant la première vente
    assert math.isclose(safety, F.Z_SERVICE * fc["sigma_week"] * math.sqrt(10 / 7))
    assert F.item_forecast({}, END)["method"] == "aucune_vente"


# ---------------------------------------------------------------- alertes

def _alerts(client, h, **params):
    r = client.get("/api/v1/alerts", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_alert_lifecycle(client, registered, monkeypatch):
    _, _, h = registered
    med, prod = _scenario(client, h)
    r = client.post("/api/v1/alerts/evaluate", headers=h)
    assert r.status_code == 200 and not r.json()["errors"], r.text
    rules = {a["rule"]: a for a in _alerts(client, h)}
    assert {"lot_expiry_risk", "anomaly_price_below_cost"} <= set(rules)
    assert "Crème solaire" in rules["lot_expiry_risk"]["title"]
    # Pas de doublon à la réévaluation, le compteur d'occurrences monte
    client.post("/api/v1/alerts/evaluate", headers=h)
    again = _alerts(client, h)
    assert len(again) == len(rules)
    assert next(a for a in again if a["rule"] == "lot_expiry_risk")["occurrences"] == 2

    s = client.get("/api/v1/alerts/summary", headers=h).json()
    assert s["open"] == len(rules) and s["by_severity"]["warning"] >= 2

    # Acquittement
    risk = next(a for a in again if a["rule"] == "lot_expiry_risk")
    r = client.post(f"/api/v1/alerts/{risk['id']}/acknowledge", headers=h, json={"note": "Promo lancée"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["acknowledged_by"]
    assert client.get("/api/v1/alerts/summary", headers=h).json()["acknowledged"] == 1

    # Résolution automatique : la règle désactivée fait disparaître la condition
    r = client.put("/api/v1/alerts/settings", headers=h, json={"disabled_rules": ["lot_expiry_risk"],
                                                               "emails": [" "], "notify_min_severity": "warning"})
    assert r.status_code == 200, r.text
    client.post("/api/v1/alerts/evaluate", headers=h)
    assert all(a["rule"] != "lot_expiry_risk" for a in _alerts(client, h))
    resolved = _alerts(client, h, state="resolved")
    assert any(a["id"] == risk["id"] and a["resolved_at"] for a in resolved)
    assert client.post(f"/api/v1/alerts/{risk['id']}/acknowledge", headers=h, json={}).status_code == 409

    # Réglages invalides
    assert client.put("/api/v1/alerts/settings", headers=h, json={"disabled_rules": ["xxx"]}).status_code == 400
    assert client.put("/api/v1/alerts/settings", headers=h, json={"emails": ["pas-un-mail"]}).status_code == 400

    # Droits : un caissier voit le compteur mais ne gère pas
    hc = _cashier(client, h)
    assert client.get("/api/v1/alerts/summary", headers=hc).status_code in (200, 403)
    assert client.post("/api/v1/alerts/evaluate", headers=hc).status_code == 403
    assert client.put("/api/v1/alerts/settings", headers=hc, json={}).status_code == 403


def test_escalation_and_notifications(client, registered, monkeypatch):
    payload, _, h = registered
    _scenario(client, h)
    client.put("/api/v1/alerts/settings", headers=h, json={
        "emails": ["pharmacien@example.com"], "whatsapp_numbers": ["+509 3700 0000"],
        "notify_min_severity": "warning"})
    r = client.post("/api/v1/alerts/evaluate", headers=h).json()
    assert r["notified"] >= 2
    notes = client.get("/api/v1/alerts/notifications", headers=h).json()
    assert {n["channel"] for n in notes} == {"email", "whatsapp"}
    assert all(n["status"] == "demo" for n in notes)
    # Déjà notifiées : rien de nouveau
    assert client.post("/api/v1/alerts/evaluate", headers=h).json()["notified"] == 0

    # Une alerte acquittée dont la gravité monte est rouverte et renotifiée
    a = next(x for x in _alerts(client, h) if x["rule"] == "anomaly_price_below_cost")
    client.post(f"/api/v1/alerts/{a['id']}/acknowledge", headers=h, json={})
    from app.services import alerts as svc
    monkeypatch.setitem(svc.ANOMALY_SEVERITY, "price_below_cost", "critical")

    sent = []
    monkeypatch.setattr(notify.settings, "SMTP_HOST", "smtp.test")

    class _SMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **k):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            sent.append(msg)
    monkeypatch.setattr(notify.smtplib, "SMTP", _SMTP)
    r = client.post("/api/v1/alerts/evaluate", headers=h).json()
    assert r["notified"] == 1
    b = next(x for x in _alerts(client, h) if x["id"] == a["id"])
    assert b["status"] == "open" and b["severity"] == "critical"
    assert len(sent) == 1 and "sous le coût" in sent[0]["Subject"]


def test_alerts_tenant_isolation_and_background(client, registered):
    _, _, h = registered
    _scenario(client, h)
    client.post("/api/v1/alerts/evaluate", headers=h)
    # Autre pharmacie : aucune alerte visible
    _, tokens = _register(client)
    h2 = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert _alerts(client, h2) == []
    # Boucle d'arrière-plan : réévalue les pharmacies dont l'évaluation est ancienne
    with TestSession() as db:
        for a in db.scalars(select(Alert)):
            a.last_seen_at = datetime.now(UTC) - timedelta(days=1)
        db.execute(Alert.__table__.update().values(occurrences=1))
        from app.models.alert import AlertSettings
        db.execute(AlertSettings.__table__.update().values(last_evaluated_at=datetime.now(UTC) - timedelta(hours=1)))
        db.commit()
    from app.services import alerts as svc
    assert svc.evaluate_all_tenants() >= 1
    with TestSession() as db:
        assert db.scalar(select(Alert.occurrences).where(Alert.rule == "lot_expiry_risk")) == 2
        assert db.scalar(select(AlertNotification.id)) is None     # aucun destinataire configuré


def test_forecast_endpoints(client, registered):
    _, _, h = registered
    med, _ = _scenario(client, h)
    r = client.get("/api/v1/ai/forecast", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    [row] = [x for x in body["items"] if x["item_id"] == med["id"]]
    assert row["avg_daily"] > 0 and row["reliability"] == "données insuffisantes" and row["stock"] == 4
    d = client.get(f"/api/v1/ai/forecast/medication/{med['id']}", headers=h).json()
    assert len(d["history"]) == 90 and len(d["forecast"]) == 28 and d["today_qty"] == 9
    assert d["forecast"][0]["lower"] <= d["forecast"][0]["qty"] <= d["forecast"][0]["upper"]
    assert client.get("/api/v1/ai/forecast/medication/xyz", headers=h).status_code == 404
    hc = _cashier(client, h)
    assert client.get("/api/v1/ai/forecast", headers=hc).status_code == 403
