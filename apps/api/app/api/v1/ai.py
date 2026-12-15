"""Pharmacy AI : analyses (réapprovisionnement, péremption, anomalies) et copilote de gestion."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.config import settings
from app.core.deps import require_permission, tenant_db
from app.models.tenant import Tenant
from app.models.user import User
from app.services.ai import copilot, insights

router = APIRouter(prefix="/ai", tags=["pharmacy-ai"])


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class CopilotIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)


class OrderLine(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: str
    quantity: float = Field(gt=0, le=100000)
    supplier_id: str | None = None


class DraftOrdersIn(BaseModel):
    lines: list[OrderLine] = Field(min_length=1, max_length=200)


@router.get("/status")
def ai_status(_: User = Depends(require_permission("ai.read"))):
    return {"engine": "claude" if settings.ANTHROPIC_API_KEY else "demo",
            "model": settings.AI_MODEL if settings.ANTHROPIC_API_KEY else None}


@router.get("/insights")
def get_insights(db: Session = Depends(tenant_db), _: User = Depends(require_permission("ai.read"))):
    return insights.summary(db)


@router.post("/reorder/draft-orders", status_code=201)
def draft_orders(payload: DraftOrdersIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("procurement.write"))):
    orders, skipped = insights.create_draft_orders(db, [ln.model_dump() for ln in payload.lines], user.id)
    if not orders:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Aucun bon créé : renseignez un fournisseur habituel pour ces articles"
                            + (f" ({', '.join(skipped)})" if skipped else ""))
    log_action(db, user, "ai.reorder.draft_orders", "purchase_order", ",".join(str(o.id) for o in orders),
               {"lines": len(payload.lines), "skipped": skipped})
    return {"orders": [{"id": str(o.id), "order_number": o.order_number, "total": float(o.total_amount)} for o in orders],
            "skipped": skipped}


@router.post("/copilot")
def ask(payload: CopilotIn, db: Session = Depends(tenant_db), user: User = Depends(require_permission("ai.read"))):
    if payload.messages[-1].role != "user":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Le dernier message doit venir de l'utilisateur")
    t = db.get(Tenant, user.tenant_id)
    res = copilot.answer(db, user.tenant_id, t.name if t else "la pharmacie", [m.model_dump() for m in payload.messages])
    log_action(db, user, "ai.copilot.ask", "copilot", None,
               {"question": payload.messages[-1].content[:300], "engine": res.engine, "tools": res.tools})
    return {"reply": res.reply, "engine": res.engine, "model": res.model, "tools": res.tools}
