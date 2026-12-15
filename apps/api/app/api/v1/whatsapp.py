"""WhatsApp AI : boîte de réception de l'équipe, demandes à valider, webhook du fournisseur."""
import uuid
from datetime import datetime

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.config import settings
from app.core.db import SessionLocal, tenant_session
from app.core.deps import require_permission, tenant_db
from app.models.user import User
from app.models.whatsapp import (
    AI_MODES,
    WhatsappChannel,
    WhatsappConversation,
    WhatsappMessage,
    WhatsappRequest,
)
from app.services import whatsapp_service as svc
from app.services.ai import whatsapp_assistant

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


class ChannelIn(BaseModel):
    provider: str = Field(pattern="^(demo|meta|twilio)$")
    external_id: str | None = Field(None, max_length=64)
    display_phone: str | None = Field(None, max_length=32)
    ai_mode: str = Field(pattern="^(" + "|".join(AI_MODES) + ")$")
    pharmacy_info: str | None = Field(None, max_length=2000)
    is_active: bool = True


class BodyIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(ai|human|closed)$")


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=500)


class SimulateIn(BaseModel):
    phone: str = Field(min_length=6, max_length=32)
    name: str | None = Field(None, max_length=120)
    text: str = Field(min_length=1, max_length=2000)


def _channel_out(ch: WhatsappChannel) -> dict:
    return {"id": str(ch.id), "provider": ch.provider, "external_id": ch.external_id,
            "display_phone": ch.display_phone, "ai_mode": ch.ai_mode, "pharmacy_info": ch.pharmacy_info,
            "is_active": ch.is_active}


def _msg_out(m: WhatsappMessage, users: dict) -> dict:
    return {"id": str(m.id), "direction": m.direction, "author": m.author, "body": m.body, "status": m.status,
            "ai_meta": m.ai_meta or {}, "created_at": m.created_at.isoformat(),
            "staff_name": users.get(m.created_by)}


def _req_out(r: WhatsappRequest, conv: WhatsappConversation | None = None) -> dict:
    return {"id": str(r.id), "conversation_id": str(r.conversation_id), "kind": r.kind, "status": r.status,
            "items": r.items, "needs_prescription": r.needs_prescription, "note": r.note,
            "decision_note": r.decision_note, "created_at": r.created_at.isoformat(),
            "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            "contact": (conv.contact_name or conv.wa_phone) if conv else None}


def _get_conv(db: Session, conv_id: uuid.UUID) -> WhatsappConversation:
    c = db.get(WhatsappConversation, conv_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation introuvable")
    return c


# ----------------------------------------------------------------------------- réglages

@router.get("/status")
def ai_status(db: Session = Depends(tenant_db), _: User = Depends(require_permission("whatsapp.read"))):
    ch = svc.get_channel(db)
    return {
        "engine": whatsapp_assistant.engine_name(), "model": settings.AI_MODEL if settings.ANTHROPIC_API_KEY else None,
        "channel": _channel_out(ch),
        "meta_ready": bool(settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_APP_SECRET and settings.WHATSAPP_VERIFY_TOKEN),
        "webhook_path": "/api/v1/whatsapp/webhook/meta",
    }


@router.put("/channel")
def update_channel(payload: ChannelIn, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("whatsapp.approve"))):
    ch = svc.get_channel(db)
    if payload.provider == "meta" and not payload.external_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Indiquez l'identifiant du numéro (phone_number_id) Meta")
    if payload.external_id and db.scalar(select(func.count()).select_from(WhatsappChannel).where(
            WhatsappChannel.external_id == payload.external_id, WhatsappChannel.id != ch.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ce numéro est déjà relié à un autre canal")
    for k, v in payload.model_dump().items():
        setattr(ch, k, v or None if k in ("external_id", "display_phone", "pharmacy_info") else v)
    db.flush()
    log_action(db, user, "whatsapp.channel.update", "whatsapp_channel", str(ch.id), payload.model_dump())
    return _channel_out(ch)


# ----------------------------------------------------------------------------- boîte de réception

@router.get("/conversations")
def conversations(db: Session = Depends(tenant_db), _: User = Depends(require_permission("whatsapp.read")),
                  status_: str | None = Query(None, alias="status", pattern="^(ai|human|closed|open)$"),
                  limit: int = Query(100, ge=1, le=300)):
    stmt = select(WhatsappConversation).order_by(WhatsappConversation.last_message_at.desc().nulls_last())
    if status_ == "open":
        stmt = stmt.where(WhatsappConversation.status != "closed")
    elif status_:
        stmt = stmt.where(WhatsappConversation.status == status_)
    convs = db.scalars(stmt.limit(limit)).all()
    ids = [c.id for c in convs]
    last = {}
    pending = {}
    drafts = {}
    if ids:
        sub = select(WhatsappMessage.conversation_id, func.max(WhatsappMessage.created_at).label("mx")) \
            .where(WhatsappMessage.conversation_id.in_(ids)).group_by(WhatsappMessage.conversation_id).subquery()
        for m in db.scalars(select(WhatsappMessage).join(sub, (sub.c.conversation_id == WhatsappMessage.conversation_id)
                                                         & (sub.c.mx == WhatsappMessage.created_at))):
            last[m.conversation_id] = m
        pending = dict(db.execute(select(WhatsappRequest.conversation_id, func.count()).where(
            WhatsappRequest.conversation_id.in_(ids), WhatsappRequest.status == "pending")
            .group_by(WhatsappRequest.conversation_id)).all())
        drafts = dict(db.execute(select(WhatsappMessage.conversation_id, func.count()).where(
            WhatsappMessage.conversation_id.in_(ids), WhatsappMessage.status == "draft")
            .group_by(WhatsappMessage.conversation_id)).all())
    return [{
        "id": str(c.id), "wa_phone": c.wa_phone, "contact_name": c.contact_name, "status": c.status,
        "handoff_reason": c.handoff_reason, "unread": c.unread,
        "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
        "last_message": ({"body": last[c.id].body[:140], "author": last[c.id].author} if c.id in last else None),
        "pending_requests": pending.get(c.id, 0), "drafts": drafts.get(c.id, 0),
    } for c in convs]


@router.get("/conversations/{conv_id}")
def conversation(conv_id: uuid.UUID, db: Session = Depends(tenant_db),
                 _: User = Depends(require_permission("whatsapp.read"))):
    c = _get_conv(db, conv_id)
    c.unread = 0
    msgs = db.scalars(select(WhatsappMessage).where(WhatsappMessage.conversation_id == c.id)
                      .order_by(WhatsappMessage.created_at, WhatsappMessage.id)).all()
    users = dict(db.execute(select(User.id, User.full_name)).all())
    reqs = db.scalars(select(WhatsappRequest).where(WhatsappRequest.conversation_id == c.id)
                      .order_by(WhatsappRequest.created_at.desc())).all()
    return {"id": str(c.id), "wa_phone": c.wa_phone, "contact_name": c.contact_name, "status": c.status,
            "handoff_reason": c.handoff_reason, "messages": [_msg_out(m, users) for m in msgs],
            "requests": [_req_out(r) for r in reqs]}


@router.post("/conversations/{conv_id}/messages", status_code=201)
def reply(conv_id: uuid.UUID, payload: BodyIn, db: Session = Depends(tenant_db),
          user: User = Depends(require_permission("whatsapp.write"))):
    c = _get_conv(db, conv_id)
    m = svc.staff_reply(db, svc.get_channel(db), c, payload.body.strip(), user.id)
    log_action(db, user, "whatsapp.message.send", "whatsapp_message", str(m.id), {"conversation": str(c.id)})
    return _msg_out(m, {user.id: user.full_name})


@router.post("/conversations/{conv_id}/status")
def set_status(conv_id: uuid.UUID, payload: StatusIn, db: Session = Depends(tenant_db),
               user: User = Depends(require_permission("whatsapp.write"))):
    c = _get_conv(db, conv_id)
    c.status = payload.status
    c.handoff_reason = {"human": "Reprise par l'équipe", "ai": None, "closed": None}[payload.status]
    log_action(db, user, "whatsapp.conversation.status", "whatsapp_conversation", str(c.id), payload.model_dump())
    return {"id": str(c.id), "status": c.status}


@router.post("/messages/{msg_id}/approve")
def approve_draft(msg_id: uuid.UUID, payload: BodyIn | None = None, db: Session = Depends(tenant_db),
                  user: User = Depends(require_permission("whatsapp.write"))):
    m = db.get(WhatsappMessage, msg_id)
    if not m or m.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Brouillon introuvable ou déjà traité")
    meta = dict(m.ai_meta or {})
    if payload and payload.body.strip() != m.body:
        meta["edited_from"] = m.body
        m.body = payload.body.strip()
    meta["approved_by"] = str(user.id)
    m.ai_meta, m.created_by = meta, user.id
    c = db.get(WhatsappConversation, m.conversation_id)
    svc.deliver(db, svc.get_channel(db), c, m)
    log_action(db, user, "whatsapp.draft.approve", "whatsapp_message", str(m.id), {"edited": "edited_from" in meta})
    return _msg_out(m, {user.id: user.full_name})


@router.post("/messages/{msg_id}/reject")
def reject_draft(msg_id: uuid.UUID, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("whatsapp.write"))):
    m = db.get(WhatsappMessage, msg_id)
    if not m or m.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Brouillon introuvable ou déjà traité")
    m.status = "rejected"
    log_action(db, user, "whatsapp.draft.reject", "whatsapp_message", str(m.id), {})
    return {"id": str(m.id), "status": m.status}


@router.get("/requests")
def requests(db: Session = Depends(tenant_db), _: User = Depends(require_permission("whatsapp.read")),
             status_: str = Query("pending", alias="status", pattern="^(pending|approved|rejected|all)$")):
    stmt = select(WhatsappRequest).order_by(WhatsappRequest.created_at.desc()).limit(200)
    if status_ != "all":
        stmt = stmt.where(WhatsappRequest.status == status_)
    reqs = db.scalars(stmt).all()
    convs = {c.id: c for c in db.scalars(select(WhatsappConversation).where(
        WhatsappConversation.id.in_({r.conversation_id for r in reqs})))} if reqs else {}
    return [_req_out(r, convs.get(r.conversation_id)) for r in reqs]


@router.post("/requests/{req_id}/decide")
def decide(req_id: uuid.UUID, payload: DecisionIn, db: Session = Depends(tenant_db),
           user: User = Depends(require_permission("whatsapp.approve"))):
    r = db.get(WhatsappRequest, req_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Demande introuvable")
    try:
        m = svc.decide_request(db, svc.get_channel(db), r, payload.approve, payload.note, user.id)
    except svc.WhatsappError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    log_action(db, user, "whatsapp.request.decide", "whatsapp_request", str(r.id), payload.model_dump())
    return {"request": _req_out(r), "message": _msg_out(m, {user.id: user.full_name})}


@router.post("/simulate", status_code=201)
def simulate(payload: SimulateIn, db: Session = Depends(tenant_db),
             user: User = Depends(require_permission("whatsapp.write"))):
    """Simulateur : un message « client » traité comme s'il arrivait de WhatsApp (canal démo uniquement)."""
    ch = svc.get_channel(db)
    if ch.provider != "demo":
        raise HTTPException(status.HTTP_409_CONFLICT, "Simulateur disponible seulement avec le canal de démonstration")
    conv, _msg = svc.ingest(db, ch, payload.phone, payload.name, payload.text)
    reply_msg = svc.run_assistant(db, ch, conv)
    return {"conversation_id": str(conv.id), "reply": reply_msg.body if reply_msg else None,
            "reply_status": reply_msg.status if reply_msg else None, "status": conv.status}


# ----------------------------------------------------------------------------- webhook Meta (public)

@router.get("/webhook/meta")
def meta_verify(mode: str = Query(None, alias="hub.mode"), token: str = Query(None, alias="hub.verify_token"),
                challenge: str = Query(None, alias="hub.challenge")):
    if mode == "subscribe" and settings.WHATSAPP_VERIFY_TOKEN and token == settings.WHATSAPP_VERIFY_TOKEN:
        return Response(challenge or "", media_type="text/plain")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Vérification refusée")


def _answer_later(tenant_id: str, channel_id: str, conv_id: str) -> None:
    with tenant_session(tenant_id) as db:
        ch = db.get(WhatsappChannel, uuid.UUID(channel_id))
        conv = db.get(WhatsappConversation, uuid.UUID(conv_id))
        if ch and conv:
            svc.run_assistant(db, ch, conv)


@router.post("/webhook/meta")
async def meta_receive(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not svc.verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Signature invalide")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "JSON invalide")
    for m in svc.parse_meta(payload):
        # Recherche du canal sans contexte de pharmacie (connexion propriétaire), puis traitement isolé par RLS
        with SessionLocal() as lookup:
            row = lookup.execute(select(WhatsappChannel.id, WhatsappChannel.tenant_id).where(
                WhatsappChannel.external_id == m["phone_number_id"], WhatsappChannel.provider == "meta",
                WhatsappChannel.is_active.is_(True))).first()
        if not row:
            continue
        channel_id, tenant_id = row
        with tenant_session(str(tenant_id)) as db:
            ch = db.get(WhatsappChannel, channel_id)
            conv, msg = svc.ingest(db, ch, m["from"], m["name"], m["text"], m["id"])
            conv_id = str(conv.id) if msg else None
        if conv_id:
            background.add_task(_answer_later, str(tenant_id), str(channel_id), conv_id)
    return {"ok": True, "at": datetime.now().isoformat()}
