"""Paiements mobiles MonCash / NatCash depuis la caisse."""
import io
import uuid

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.mobile_payment import MobilePayment
from app.models.user import User
from app.services import mobile_money as mm

router = APIRouter(prefix="/payments/mobile", tags=["payments"])


class MobilePaymentIn(BaseModel):
    provider: str = Field(pattern="^(moncash|natcash)$")
    amount: float = Field(gt=0, le=999_999)
    cash_session_id: uuid.UUID | None = None
    phone: str | None = Field(None, max_length=20)   # NatCash : numéro du client (facultatif)


class SimulateIn(BaseModel):
    outcome: str = Field("paid", pattern="^(paid|failed)$")


def _out(mp: MobilePayment) -> dict:
    d = mm.as_dict(mp)
    if mp.payment_url and mp.status == "pending":
        buf = io.BytesIO()
        segno.make(mp.payment_url, error="m").save(buf, kind="svg", scale=5, border=2, dark="#0b1220")
        d["qr_svg"] = buf.getvalue().decode()
    return d


def _get(db: Session, payment_id: uuid.UUID) -> MobilePayment:
    mp = db.get(MobilePayment, payment_id)
    if not mp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paiement introuvable")
    return mp


@router.get("/providers")
def providers(_: User = Depends(require_permission("pos.read"))):
    return mm.overview()


@router.post("", status_code=201)
def create_payment(payload: MobilePaymentIn, db: Session = Depends(tenant_db),
                   user: User = Depends(require_permission("pos.write"))):
    try:
        mp = mm.create(db, user.tenant_id, user.id, provider=payload.provider, amount=payload.amount,
                       cash_session_id=payload.cash_session_id, phone=payload.phone)
    except mm.MobileMoneyError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY if "injoignable" in str(err) or "refusée" in str(err)
                            else status.HTTP_400_BAD_REQUEST, str(err))
    log_action(db, user, "payments.mobile.create", "mobile_payment", str(mp.id),
               {"provider": mp.provider, "amount": float(mp.amount), "mode": mp.mode})
    return _out(mp)


@router.get("/{payment_id}")
def get_payment(payment_id: uuid.UUID, db: Session = Depends(tenant_db),
                _: User = Depends(require_permission("pos.read"))):
    """Statut à jour : la caisse appelle cette route toutes les 3 secondes pendant l'attente."""
    try:
        return _out(mm.refresh(db, _get(db, payment_id)))
    except mm.MobileMoneyError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err))


@router.post("/{payment_id}/simulate")
def simulate(payment_id: uuid.UUID, payload: SimulateIn, db: Session = Depends(tenant_db),
             user: User = Depends(require_permission("pos.write"))):
    try:
        mp = mm.simulate(db, _get(db, payment_id), payload.outcome)
    except mm.MobileMoneyError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err))
    log_action(db, user, "payments.mobile.simulate", "mobile_payment", str(mp.id), {"outcome": payload.outcome})
    return _out(mp)


@router.post("/{payment_id}/cancel")
def cancel(payment_id: uuid.UUID, db: Session = Depends(tenant_db),
           user: User = Depends(require_permission("pos.write"))):
    mp = mm.cancel(db, _get(db, payment_id))
    log_action(db, user, "payments.mobile.cancel", "mobile_payment", str(mp.id), {})
    return _out(mp)


public_router = APIRouter(prefix="/payments/mobile", tags=["payments"])


@public_router.api_route("/natcash/callback", methods=["GET", "POST"], response_class=HTMLResponse)
async def natcash_callback(request: Request):
    """Retour NatCash (navigateur du client ou notification) : signature vérifiée, puis statut relu auprès
    de Natcom. Sans session utilisateur : la pharmacie est retrouvée par le numéro de commande."""
    from app.core.db import SessionLocal

    params = dict(request.query_params)
    if request.method == "POST":
        try:
            params |= await request.json()
        except Exception:
            params |= dict(await request.form())
    order = str(params.get("orderNumber") or params.get("orderId") or "")
    try:
        code = int(params.get("code", -99))
    except (TypeError, ValueError):
        code = -99
    if not order or not mm.natcash_callback_valid(order, code, str(params.get("signature") or "")):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Signature invalide")
    with SessionLocal() as db:
        mp = db.scalar(select(MobilePayment).where(MobilePayment.order_id == order))
        if mp:
            try:
                mm.refresh(db, mp)
                db.commit()
            except mm.MobileMoneyError:
                db.rollback()
    return HTMLResponse("<!doctype html><meta charset=utf-8><title>NatCash</title>"
                        "<body style='font-family:sans-serif;text-align:center;padding:3em'>"
                        "<h2>Paiement transmis à la pharmacie</h2><p>Vous pouvez fermer cette page. Mèsi !</p>")
