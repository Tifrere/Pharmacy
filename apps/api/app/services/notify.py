"""Envoi de messages sortants (e-mail SMTP, WhatsApp via le canal Meta) pour les rapports et les alertes.

Statuts renvoyés : « sent », « demo » (rien n'est configuré : envoi simulé et tracé) ou « failed » (motif).
"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings

Result = tuple[str, str | None, str | None]   # (statut, identifiant fournisseur, erreur)


def send_email(recipient: str, subject: str, body: str, attachment: tuple[str, bytes, str] | None = None) -> Result:
    if not settings.SMTP_HOST:
        return "demo", None, None
    msg = EmailMessage()
    msg["Subject"] = subject[:200]
    msg["From"] = settings.SMTP_FROM
    msg["To"] = recipient
    msg.set_content(body)
    if attachment:
        name, content, ctype = attachment
        maintype, _, subtype = (ctype or "application/octet-stream").split(";")[0].partition("/")
        msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=name)
    try:
        if settings.SMTP_SSL:
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30,
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30)
        with server:
            if settings.SMTP_STARTTLS and not settings.SMTP_SSL:
                server.starttls(context=ssl.create_default_context())
            if settings.SMTP_USER:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
            server.send_message(msg)
        return "sent", msg.get("Message-ID"), None
    except (smtplib.SMTPException, OSError) as err:
        return "failed", None, f"SMTP : {err}"[:500]


def _meta_channel(db: Session):
    from app.models.whatsapp import WhatsappChannel
    ch = db.scalar(select(WhatsappChannel).where(WhatsappChannel.is_active.is_(True)).limit(1))
    if not ch or ch.provider == "demo":
        return None, ("demo", None, None)
    if ch.provider != "meta":
        return None, ("failed", None, f"Fournisseur WhatsApp « {ch.provider} » pas encore branché")
    if not (settings.WHATSAPP_ACCESS_TOKEN and ch.external_id):
        return None, ("failed", None, "Canal Meta incomplet : jeton d'accès ou identifiant du numéro manquant")
    return ch, None


def _post_message(ch, number: str, payload: dict, template_used: bool) -> Result:
    r = httpx.post(f"{settings.WHATSAPP_GRAPH_URL}/{ch.external_id}/messages", timeout=30,
                   headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"},
                   json={"messaging_product": "whatsapp", "recipient_type": "individual",
                         "to": number.lstrip("+"), **payload})
    if r.status_code >= 400:
        hint = "" if template_used else " (hors fenêtre de 24 h, WhatsApp exige un modèle approuvé)"
        return "failed", None, f"Meta a refusé l'envoi (HTTP {r.status_code}){hint} : {r.text[:200]}"
    return "sent", (r.json().get("messages") or [{}])[0].get("id"), None


def send_whatsapp_text(db: Session, number: str, body: str, template: str | None = None) -> Result:
    """Texte simple, ou modèle approuvé (une variable {{1}} dans le corps) si `template` est fourni."""
    ch, res = _meta_channel(db)
    if not ch:
        return res
    try:
        if template:
            payload = {"type": "template", "template": {
                "name": template, "language": {"code": settings.WHATSAPP_REPORT_TEMPLATE_LANG},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": body[:1000]}]}]}}
        else:
            payload = {"type": "text", "text": {"preview_url": False, "body": body[:4000]}}
        return _post_message(ch, number, payload, bool(template))
    except httpx.HTTPError as err:
        return "failed", None, f"WhatsApp : {err}"[:500]


def send_whatsapp_document(db: Session, number: str, file_name: str, content: bytes, ctype: str, caption: str,
                           template: str | None = None, template_text: str = "") -> Result:
    ch, res = _meta_channel(db)
    if not ch:
        return res
    ctype = (ctype or "application/octet-stream").split(";")[0]
    try:
        up = httpx.post(f"{settings.WHATSAPP_GRAPH_URL}/{ch.external_id}/media", timeout=60,
                        headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN}"},
                        data={"messaging_product": "whatsapp", "type": ctype},
                        files={"file": (file_name, content, ctype)})
        if up.status_code >= 400:
            return "failed", None, f"Meta a refusé le fichier (HTTP {up.status_code}) : {up.text[:200]}"
        doc = {"id": up.json().get("id"), "filename": file_name}
        if template:
            payload = {"type": "template", "template": {
                "name": template, "language": {"code": settings.WHATSAPP_REPORT_TEMPLATE_LANG},
                "components": [
                    {"type": "header", "parameters": [{"type": "document", "document": doc}]},
                    {"type": "body", "parameters": [{"type": "text", "text": template_text[:200]}]},
                ]}}
        else:
            payload = {"type": "document", "document": doc | {"caption": caption[:900]}}
        return _post_message(ch, number, payload, bool(template))
    except httpx.HTTPError as err:
        return "failed", None, f"WhatsApp : {err}"[:500]
