"""Rapports planifiés : création, validation, calendrier, exécution par la boucle, envois, droits."""
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.services import notify
from app.services.reports import scheduling as sched
from tests.conftest import *  # noqa
from tests.test_cash_finance import _cashier
from tests.test_reports_engine import _day_with_sales

TZ = ZoneInfo("America/Port-au-Prince")


def test_calendar_and_periods():
    s = SimpleNamespace(frequency="daily", hour=23, minute=0, weekday=None, day_of_month=None)
    after = datetime(2026, 12, 16, 22, 0, tzinfo=TZ)
    assert sched.next_run(s, after) == datetime(2026, 12, 16, 23, 0, tzinfo=TZ)
    assert sched.next_run(s, datetime(2026, 12, 16, 23, 0, tzinfo=TZ)) == datetime(2026, 12, 17, 23, 0, tzinfo=TZ)
    s = SimpleNamespace(frequency="weekly", hour=7, minute=30, weekday=0, day_of_month=None)   # lundi 7 h 30
    assert sched.next_run(s, after) == datetime(2026, 12, 21, 7, 30, tzinfo=TZ)
    s = SimpleNamespace(frequency="monthly", hour=6, minute=0, weekday=None, day_of_month=1)
    nr = sched.next_run(s, after)
    assert nr == datetime(2027, 1, 1, 6, 0, tzinfo=TZ) and nr.tzinfo == UTC

    today = date(2026, 12, 16)  # mercredi
    assert sched.period_bounds("previous_week", today) == (date(2026, 12, 7), date(2026, 12, 13))
    assert sched.period_bounds("previous_month", today) == (date(2026, 11, 1), date(2026, 11, 30))
    assert sched.period_bounds("month_to_date", today) == (date(2026, 12, 1), today)
    assert sched.period_bounds("yesterday", today) == (date(2026, 12, 15),) * 2


def _create(client, h, **kw):
    body = {"report_code": "daily_sales", "format": "pdf", "period": "today", "frequency": "daily", "hour": 23,
            "emails": ["direction@example.com"], "whatsapp_numbers": ["+509 37 00 00 00"]} | kw
    return client.post("/api/v1/reports/schedules", headers=h, json=body)


def test_schedule_lifecycle_and_delivery(client, registered, monkeypatch):
    _, _, h = registered
    _day_with_sales(client, h)

    # Validation
    assert _create(client, h, emails=[], whatsapp_numbers=[]).status_code == 400
    assert _create(client, h, emails=["pas-une-adresse"]).status_code == 400
    assert _create(client, h, period=None).status_code == 400
    assert _create(client, h, frequency="weekly").status_code == 400            # jour de la semaine manquant
    assert _create(client, h, format="docx").status_code == 422

    r = _create(client, h, params={"warehouse_id": None})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["when"] == "Chaque jour à 23:00" and s["whatsapp_numbers"] == ["+50937000000"]
    assert s["next_run_at"] and s["last_status"] is None

    # Envoi immédiat : e-mail et WhatsApp simulés (pas de SMTP, canal WhatsApp en démo)
    r = client.post(f"/api/v1/reports/schedules/{s['id']}/run-now", headers=h).json()
    assert r["schedule"]["last_status"] == "demo" and r["schedule"]["next_run_at"] == s["next_run_at"]
    assert sorted((d["channel"], d["status"]) for d in r["deliveries"]) == [("email", "demo"), ("whatsapp", "demo")]
    ex = client.get("/api/v1/reports/executions", headers=h).json()[0]
    assert ex["trigger"] == "schedule" and ex["params"]["date"]

    # SMTP configuré : l'e-mail part avec la pièce jointe
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append(("connect", host, port))
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def starttls(self, context):
            sent.append(("starttls",))
        def login(self, u, p):
            sent.append(("login", u))
        def send_message(self, msg):
            att = next(msg.iter_attachments())
            sent.append(("send", msg["To"], att.get_filename(), len(att.get_payload(decode=True))))

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_USER", "rapports")
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)

    # La boucle exécute ce qui est arrivé à échéance, une seule fois, puis décale l'échéance
    later = datetime.now(UTC) + timedelta(days=1, hours=1)
    assert sched.process_due(later) == 1
    assert sched.process_due(later) == 0
    [send] = [x for x in sent if x[0] == "send"]
    assert send[1] == "direction@example.com" and send[2].endswith(".pdf") and send[3] > 1000
    s2 = next(x for x in client.get("/api/v1/reports/schedules", headers=h).json() if x["id"] == s["id"])
    assert s2["last_status"] == "success" and s2["next_run_at"] > later.isoformat()
    deliveries = client.get(f"/api/v1/reports/deliveries?schedule_id={s['id']}", headers=h).json()
    assert [d["status"] for d in deliveries if d["channel"] == "email"][0] == "sent"

    # Échec SMTP : enregistré, la boucle continue
    def broken(*a, **k):
        raise OSError("connexion refusée")
    monkeypatch.setattr(notify.smtplib, "SMTP", broken)
    client.post(f"/api/v1/reports/schedules/{s['id']}/run-now", headers=h)
    s3 = next(x for x in client.get("/api/v1/reports/schedules", headers=h).json() if x["id"] == s["id"])
    assert s3["last_status"] == "partial" and "connexion refusée" in s3["last_error"]

    # Pause : plus exécutée par la boucle
    assert client.patch(f"/api/v1/reports/schedules/{s['id']}", headers=h, json={"is_active": False}).json()[
        "is_active"] is False
    assert sched.process_due(later + timedelta(days=3)) == 0
    assert client.delete(f"/api/v1/reports/schedules/{s['id']}", headers=h).status_code == 204
    assert client.get("/api/v1/reports/schedules", headers=h).json() == []


def test_schedule_rights_and_isolation(client, registered, registered_other):
    _, _, h = registered
    hc = _cashier(client, h)
    # Le caissier peut lire le rapport mais pas planifier d'envoi
    assert _create(client, hc).status_code == 403
    assert client.get("/api/v1/reports/scheduling/options", headers=hc).json()["can_schedule"] is False
    s = _create(client, h, report_code="executive_summary", period="previous_month", frequency="monthly",
                day_of_month=1, hour=7).json()
    assert s["when"] == "Le 1 de chaque mois à 07:00" and s["period_label"] == "Mois précédent"
    assert all(x["id"] != s["id"] for x in client.get("/api/v1/reports/schedules", headers=hc).json())

    _, _, h2 = registered_other
    assert client.get("/api/v1/reports/schedules", headers=h2).json() == []
    assert client.post(f"/api/v1/reports/schedules/{s['id']}/run-now", headers=h2).status_code == 404

    # Exécutée par la boucle avec les droits de son créateur : dates du mois précédent
    sched.process_due(datetime.now(UTC) + timedelta(days=40))
    ex = client.get("/api/v1/reports/executions?code=executive_summary", headers=h).json()[0]
    assert ex["trigger"] == "schedule" and ex["params"]["date_from"].endswith("-01")
