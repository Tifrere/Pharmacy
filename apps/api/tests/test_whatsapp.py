"""WhatsApp AI : simulateur (moteur démo), garde-fous, brouillons, moteur Claude (client factice), webhook Meta."""
import hashlib
import hmac
import json
from types import SimpleNamespace

from app.core.config import settings
from app.services import whatsapp_service
from app.services.ai import whatsapp_assistant
from tests.conftest import *  # noqa
from tests.test_sales_dispensing import _setup


def _sim(client, h, text, phone="+50937000001", name="Marie"):
    r = client.post("/api/v1/whatsapp/simulate", headers=h, json={"phone": phone, "name": name, "text": text})
    assert r.status_code == 201, r.text
    return r.json()


def test_demo_assistant_reservation_and_validation(client, registered, registered_other):
    _, _, h = registered
    med, *_ = _setup(client, h)
    st = client.get("/api/v1/whatsapp/status", headers=h).json()
    assert st["engine"] == "demo" and st["channel"]["provider"] == "demo"

    r = _sim(client, h, "Bonjour, avez-vous de l'amoxicilline ?")
    assert "Amoxicilline 500 mg" in r["reply"] and "250 HTG" in r["reply"] and "ordonnance" in r["reply"]
    assert r["status"] == "ai"

    r = _sim(client, h, "Je voudrais réserver de l'amoxicilline")
    assert "réservation" in r["reply"] and "ordonnance" in r["reply"]
    reqs = client.get("/api/v1/whatsapp/requests", headers=h).json()
    assert len(reqs) == 1 and reqs[0]["needs_prescription"] and reqs[0]["items"][0]["item_id"] == med["id"]

    # Créole
    r = _sim(client, h, "Bonjou, eske nou genyen amoxicilline ?", phone="+50937000002", name="Jean")
    assert "disponib" in r["reply"] and "preskripsyon" in r["reply"]

    # Validation par l'équipe → message au client, demande close
    d = client.post(f"/api/v1/whatsapp/requests/{reqs[0]['id']}/decide", headers=h,
                    json={"approve": True, "note": "Disponible dès 14 h."})
    assert d.status_code == 200, d.text
    assert "confirmée" in d.json()["message"]["body"] and "ordonnance" in d.json()["message"]["body"]
    assert client.post(f"/api/v1/whatsapp/requests/{reqs[0]['id']}/decide", headers=h,
                       json={"approve": False}).status_code == 409
    convs = client.get("/api/v1/whatsapp/conversations", headers=h).json()
    assert len(convs) == 2
    marie = next(c for c in convs if c["contact_name"] == "Marie")
    detail = client.get(f"/api/v1/whatsapp/conversations/{marie['id']}", headers=h).json()
    assert [m["author"] for m in detail["messages"]] == ["customer", "ai", "customer", "ai", "staff"]
    assert detail["status"] == "human"     # l'équipe a répondu : elle garde la main

    # Isolation entre pharmacies
    _, _, h2 = registered_other
    assert client.get("/api/v1/whatsapp/conversations", headers=h2).json() == []
    assert client.get(f"/api/v1/whatsapp/conversations/{marie['id']}", headers=h2).status_code == 404


def test_guardrails_and_draft_mode(client, registered):
    _, _, h = registered
    _setup(client, h)
    # Substitution : jamais traitée par l'IA → pharmacien
    r = _sim(client, h, "Je peux prendre de l'ibuprofène à la place de l'amoxicilline ?")
    assert r["status"] == "human" and "pharmacien" in r["reply"]
    assert _sim(client, h, "Alors ?")["reply"] is None           # l'IA ne répond plus
    # Urgence
    r = _sim(client, h, "Mon fils a fait une overdose", phone="+50937000009")
    assert "urgences" in r["reply"] and r["status"] == "human"

    # Mode brouillon : la réponse attend la validation de l'équipe
    ch = client.get("/api/v1/whatsapp/status", headers=h).json()["channel"]
    assert client.put("/api/v1/whatsapp/channel", headers=h, json={**ch, "ai_mode": "draft",
                      "pharmacy_info": "Ouvert de 8 h à 20 h, rue Grégoire, Pétion-Ville."}).status_code == 200
    r = _sim(client, h, "Quels sont vos horaires ?", phone="+50937000010")
    assert r["reply_status"] == "draft" and "8 h à 20 h" in r["reply"]
    conv = client.get(f"/api/v1/whatsapp/conversations/{r['conversation_id']}", headers=h).json()
    draft = conv["messages"][-1]
    ok = client.post(f"/api/v1/whatsapp/messages/{draft['id']}/approve", headers=h,
                     json={"body": "Nous sommes ouverts de 8 h à 20 h, du lundi au samedi."})
    assert ok.status_code == 200 and ok.json()["status"] == "sent"
    assert ok.json()["ai_meta"]["edited_from"].startswith("Pharmacie")


class _FakeClient:
    """Client Anthropic factice : renvoie des réponses préparées et garde les requêtes reçues."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        return self.responses.pop(0)


def _resp(stop, *blocks):
    return SimpleNamespace(stop_reason=stop, content=list(blocks), model="claude-opus-5-5")


def test_claude_engine_tool_loop(client, registered, monkeypatch):
    _, _, h = registered
    med, *_ = _setup(client, h)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key")
    fake = _FakeClient([
        _resp("tool_use", SimpleNamespace(type="tool_use", id="t1", name="search_catalog", input={"query": "amoxicilline"})),
        _resp("tool_use", SimpleNamespace(type="text", text="Je vous la réserve."),
              SimpleNamespace(type="tool_use", id="t2", name="create_request",
                              input={"kind": "reservation", "note": "Client Marie",
                                     "items": [{"item_type": "medication", "item_id": med["id"], "quantity": 2}]})),
        _resp("end_turn", SimpleNamespace(type="text", text="C'est noté : l'équipe confirme votre réservation ici. "
                                                            "Apportez l'ordonnance.")),
        _resp("refusal"),
    ])
    monkeypatch.setattr(whatsapp_assistant, "_client", fake)

    r = _sim(client, h, "Réservez-moi 2 boîtes d'amoxicilline svp")
    assert r["reply"].startswith("C'est noté") and r["status"] == "ai"
    first = fake.calls[0]
    assert first["model"] == settings.AI_MODEL and first["fallbacks"] == "default"
    assert first["output_config"] == {"effort": settings.AI_EFFORT}
    assert all(t["strict"] for t in first["tools"])
    # Résultat de l'outil renvoyé à Claude avec le prix réel
    tool_result = fake.calls[1]["messages"][-1]["content"][0]
    assert tool_result["tool_use_id"] == "t1" and "250" in tool_result["content"]
    reqs = client.get("/api/v1/whatsapp/requests", headers=h).json()
    assert reqs[0]["items"][0]["quantity"] == 2 and reqs[0]["needs_prescription"]
    conv = client.get(f"/api/v1/whatsapp/conversations/{r['conversation_id']}", headers=h).json()
    assert conv["messages"][-1]["ai_meta"]["engine"] == "claude"
    assert [t["tool"] for t in conv["messages"][-1]["ai_meta"]["tools"]] == ["search_catalog", "create_request"]

    # Refus du modèle → passage au pharmacien, message d'attente au client
    r = _sim(client, h, "Et autre chose ?")
    assert r["status"] == "human" and "pharmacien" in r["reply"]


def test_meta_webhook(client, registered, monkeypatch):
    _, _, h = registered
    _setup(client, h)
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "verif-123")
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", "secret-xyz")
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "token-abc")
    ch = client.get("/api/v1/whatsapp/status", headers=h).json()["channel"]
    assert client.put("/api/v1/whatsapp/channel", headers=h,
                      json={**ch, "provider": "meta", "external_id": "1234567890"}).status_code == 200
    assert client.post("/api/v1/whatsapp/simulate", headers=h,
                       json={"phone": "+50937000001", "text": "test"}).status_code == 409

    v = client.get("/api/v1/whatsapp/webhook/meta", params={"hub.mode": "subscribe", "hub.verify_token": "verif-123",
                                                            "hub.challenge": "42"})
    assert v.status_code == 200 and v.text == "42"
    assert client.get("/api/v1/whatsapp/webhook/meta", params={"hub.mode": "subscribe", "hub.verify_token": "x",
                                                               "hub.challenge": "42"}).status_code == 403

    sent = []

    def fake_post(url, **kw):
        sent.append((url, kw["json"]))
        return SimpleNamespace(status_code=200, json=lambda: {"messages": [{"id": "wamid.OUT1"}]}, text="")
    monkeypatch.setattr(whatsapp_service.httpx, "post", fake_post)

    payload = {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "1234567890", "display_phone_number": "50922000000"},
        "contacts": [{"wa_id": "50937111111", "profile": {"name": "Paul"}}],
        "messages": [{"from": "50937111111", "id": "wamid.IN1", "timestamp": "1765800000", "type": "text",
                      "text": {"body": "Avez-vous de l'amoxicilline ?"}}]}}]}]}
    raw = json.dumps(payload).encode()
    bad = client.post("/api/v1/whatsapp/webhook/meta", content=raw, headers={"X-Hub-Signature-256": "sha256=00"})
    assert bad.status_code == 401
    sig = "sha256=" + hmac.new(b"secret-xyz", raw, hashlib.sha256).hexdigest()
    for _ in range(2):   # Meta peut renvoyer le même message : traité une seule fois
        ok = client.post("/api/v1/whatsapp/webhook/meta", content=raw,
                         headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
        assert ok.status_code == 200
    assert len(sent) == 1
    url, body = sent[0]
    assert url.endswith("/1234567890/messages") and body["to"] == "50937111111" and "Amoxicilline" in body["text"]["body"]
    convs = client.get("/api/v1/whatsapp/conversations", headers=h).json()
    assert convs[0]["contact_name"] == "Paul" and convs[0]["wa_phone"] == "+50937111111"
