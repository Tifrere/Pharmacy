"""WhatsApp AI : réception des messages, réponse de l'assistant, envoi par le fournisseur."""
from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tenant import Tenant
from app.models.whatsapp import (
    WhatsappChannel,
    WhatsappConversation,
    WhatsappMessage,
    WhatsappRequest,
)
from app.services.ai import whatsapp_assistant as assistant

log = logging.getLogger(__name__)
SESSION_WINDOW = timedelta(hours=24)   # Meta : message libre seulement 24 h après le dernier message du client


class WhatsappError(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def get_channel(db: Session) -> WhatsappChannel:
    """Canal de la pharmacie ; un canal « démo » est créé au premier accès."""
    ch = db.scalar(select(WhatsappChannel).order_by(WhatsappChannel.created_at))
    if not ch:
        ch = WhatsappChannel(provider="demo", ai_mode="auto", is_active=True)
        db.add(ch)
        db.flush()
    return ch


def pharmacy_name(db: Session, tenant_id) -> str:
    t = db.get(Tenant, tenant_id)
    return t.name if t else "la pharmacie"


# ----------------------------------------------------------------------------- réception

def ingest(db: Session, channel: WhatsappChannel, phone: str, name: str | None, text: str,
           provider_message_id: str | None = None) -> tuple[WhatsappConversation, WhatsappMessage | None]:
    """Enregistre un message entrant. Renvoie (conversation, message) ; message None si déjà reçu."""
    phone = phone.strip()
    if provider_message_id and db.scalar(select(WhatsappMessage.id).where(
            WhatsappMessage.provider_message_id == provider_message_id)):
        conv = db.scalar(select(WhatsappConversation).where(WhatsappConversation.channel_id == channel.id,
                                                            WhatsappConversation.wa_phone == phone))
        return conv, None
    conv = db.scalar(select(WhatsappConversation).where(WhatsappConversation.channel_id == channel.id,
                                                        WhatsappConversation.wa_phone == phone))
    if not conv:
        conv = WhatsappConversation(channel_id=channel.id, wa_phone=phone, contact_name=name, status="ai", unread=0)
        db.add(conv)
        db.flush()
    if name and not conv.contact_name:
        conv.contact_name = name
    if conv.status == "closed":
        conv.status, conv.handoff_reason = "ai", None
    msg = WhatsappMessage(conversation_id=conv.id, direction="in", author="customer", body=text[:4000],
                          status="received", provider_message_id=provider_message_id)
    db.add(msg)
    conv.unread += 1
    conv.last_message_at = now()
    db.flush()
    return conv, msg


def history(db: Session, conv: WhatsappConversation, limit: int = 30) -> list[WhatsappMessage]:
    rows = db.scalars(select(WhatsappMessage).where(WhatsappMessage.conversation_id == conv.id)
                      .order_by(WhatsappMessage.created_at.desc(), WhatsappMessage.id).limit(limit)).all()
    return list(reversed(rows))


def run_assistant(db: Session, channel: WhatsappChannel, conv: WhatsappConversation) -> WhatsappMessage | None:
    """L'assistant répond si la conversation lui est confiée et que le canal l'autorise."""
    if conv.status != "ai" or channel.ai_mode == "off" or not channel.is_active:
        return None
    hist = history(db, conv)
    if not hist or hist[-1].author != "customer":
        return None
    res = assistant.reply(db, conv, hist, pharmacy_name(db, conv.tenant_id), channel.pharmacy_info)
    if res.handoff_reason:
        conv.status, conv.handoff_reason = "human", res.handoff_reason[:255]
    if not res.reply:
        db.flush()
        return None
    # En mode « brouillon », l'équipe valide chaque réponse ; les consignes d'urgence partent tout de suite.
    draft = channel.ai_mode == "draft" and res.engine != "rules"
    msg = WhatsappMessage(conversation_id=conv.id, direction="out", author="ai", body=res.reply[:4000],
                          status="draft" if draft else "sent",
                          ai_meta={"engine": res.engine, "model": res.model, "tools": res.tools,
                                   "requests": res.requests, "handoff": res.handoff_reason})
    db.add(msg)
    db.flush()
    if not draft:
        deliver(db, channel, conv, msg)
    return msg


# ----------------------------------------------------------------------------- envoi

def _within_window(db: Session, conv: WhatsappConversation) -> bool:
    last_in = db.scalar(select(WhatsappMessage.created_at).where(
        WhatsappMessage.conversation_id == conv.id, WhatsappMessage.direction == "in")
        .order_by(WhatsappMessage.created_at.desc()).limit(1))
    return bool(last_in and now() - last_in <= SESSION_WINDOW)


def deliver(db: Session, channel: WhatsappChannel, conv: WhatsappConversation, msg: WhatsappMessage) -> None:
    """Envoie le message par le fournisseur du canal ; statut sent ou failed (motif dans ai_meta)."""
    meta = dict(msg.ai_meta or {})
    try:
        if channel.provider == "demo":
            msg.provider_message_id = f"demo-{uuid.uuid4().hex[:12]}"
        elif channel.provider == "meta":
            if not (settings.WHATSAPP_ACCESS_TOKEN and channel.external_id):
                raise WhatsappError("Canal Meta incomplet : jeton d'accès ou identifiant du numéro manquant")
            if not _within_window(db, conv):
                raise WhatsappError("Plus de 24 h depuis le dernier message du client : WhatsApp exige un modèle approuvé")
            r = httpx.post(f"{settings.WHATSAPP_GRAPH_URL}/{channel.external_id}/messages", timeout=15,
                           headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"},
                           json={"messaging_product": "whatsapp", "recipient_type": "individual",
                                 "to": conv.wa_phone.lstrip("+"), "type": "text",
                                 "text": {"preview_url": False, "body": msg.body}})
            if r.status_code >= 400:
                raise WhatsappError(f"Meta a refusé l'envoi (HTTP {r.status_code}) : {r.text[:200]}")
            msg.provider_message_id = (r.json().get("messages") or [{}])[0].get("id")
        else:
            raise WhatsappError(f"Fournisseur « {channel.provider} » pas encore branché")
        msg.status = "sent"
    except (WhatsappError, httpx.HTTPError) as e:
        log.warning("WhatsApp : envoi impossible : %s", e)
        msg.status = "failed"
        meta["error"] = str(e)
    msg.ai_meta = meta
    db.flush()


def staff_reply(db: Session, channel: WhatsappChannel, conv: WhatsappConversation, body: str, user_id) -> WhatsappMessage:
    msg = WhatsappMessage(conversation_id=conv.id, direction="out", author="staff", body=body[:4000],
                          status="sent", created_by=user_id, ai_meta={})
    db.add(msg)
    if conv.status == "ai":
        conv.status, conv.handoff_reason = "human", "Reprise par l'équipe"
    conv.unread = 0
    conv.last_message_at = now()
    db.flush()
    deliver(db, channel, conv, msg)
    return msg


REQUEST_LABEL = {"reservation": "réservation", "renewal": "renouvellement d'ordonnance", "callback": "rappel"}


def decide_request(db: Session, channel: WhatsappChannel, req: WhatsappRequest, approve: bool, note: str | None,
                   user_id) -> WhatsappMessage:
    if req.status != "pending":
        raise WhatsappError("Demande déjà traitée")
    req.status = "approved" if approve else "rejected"
    req.decided_by, req.decided_at, req.decision_note = user_id, now(), note
    conv = db.get(WhatsappConversation, req.conversation_id)
    label = REQUEST_LABEL.get(req.kind, "demande")
    items = ", ".join(f"{i['name']} × {i['quantity']}" for i in req.items)
    if approve:
        body = f"Votre demande de {label} est confirmée" + (f" : {items}." if items else ".")
        if req.kind == "reservation":
            body += " Elle vous attend à la pharmacie."
        if req.needs_prescription:
            body += " Merci d'apporter l'ordonnance : un pharmacien la vérifie avant la remise."
    else:
        body = f"Nous ne pouvons pas donner suite à votre demande de {label}."
    if note:
        body += f" {note.strip()}"
    return staff_reply(db, channel, conv, body, user_id)


# ----------------------------------------------------------------------------- webhooks Meta

def verify_meta_signature(raw: bytes, header: str | None) -> bool:
    """Signature X-Hub-Signature-256 = HMAC-SHA256 du corps avec le secret de l'app Meta."""
    if not settings.WHATSAPP_APP_SECRET:
        return settings.ENV == "dev"     # en production, le secret est obligatoire
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def parse_meta(payload: dict) -> list[dict]:
    """Messages texte d'un webhook Meta : [{phone_number_id, from, name, text, id}]."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            v = change.get("value") or {}
            pnid = (v.get("metadata") or {}).get("phone_number_id")
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in v.get("contacts") or []}
            for m in v.get("messages") or []:
                if m.get("type") == "text":
                    text = (m.get("text") or {}).get("body") or ""
                elif m.get("type") in ("image", "document", "audio", "video"):
                    text = f"[{m['type']} reçu : à consulter dans WhatsApp]"
                else:
                    continue
                out.append({"phone_number_id": pnid, "from": "+" + str(m.get("from", "")).lstrip("+"),
                            "name": names.get(m.get("from")), "text": text, "id": m.get("id")})
    return out
