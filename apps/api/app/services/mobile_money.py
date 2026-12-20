"""Paiements mobiles à la caisse : MonCash (Digicel) et NatCash (Natcom).

Parcours : la caisse crée un paiement pour le montant du ticket ; le client scanne le QR code
(ou ouvre le lien) et valide sur son téléphone ; la caisse interroge le statut jusqu'à « payé » ;
la vente est alors enregistrée avec la référence de transaction. Un paiement ne sert qu'à une vente.

Sans identifiants marchands, le mode démonstration simule le parcours sans aucun appel externe
(bouton « Simuler le paiement du client »). Les identifiants se règlent dans .env (voir docs/PAIEMENTS.md).

MonCash : API REST publique de Digicel (oauth/token, v1/CreatePayment, v1/RetrieveOrderPayment).
NatCash : passerelle « online-payment » de Natcom (credential, merchant/checkTransaction), signatures
HMAC-SHA256, d'après le SDK communautaire php-natcash-sdk : à confirmer avec la documentation remise
par Natcom à la signature du contrat.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.mobile_payment import MobilePayment

PROVIDERS = {"moncash": "MonCash", "natcash": "NatCash"}
TIMEOUT = 15.0

MONCASH_HOSTS = {
    "sandbox": ("https://sandbox.moncashbutton.digicelgroup.com/Api",
                "https://sandbox.moncashbutton.digicelgroup.com/Moncash-middleware"),
    "live": ("https://moncashbutton.digicelgroup.com/Api",
             "https://moncashbutton.digicelgroup.com/Moncash-middleware"),
}
NATCASH_HOSTS = {
    "sandbox": "https://testmerchantpay.natcom.com.ht/api/online-payment/",
    "live": "https://merchantpay.natcom.com.ht/api/online-payment/",
}


class MobileMoneyError(ValueError):
    """Message affichable tel quel à la caisse."""


# ---------------------------------------------------------------- configuration

def mode(provider: str) -> str:
    if provider == "moncash":
        ok = settings.MONCASH_CLIENT_ID and settings.MONCASH_CLIENT_SECRET
        return (settings.MONCASH_MODE if settings.MONCASH_MODE in MONCASH_HOSTS else "sandbox") if ok else "demo"
    if provider == "natcash":
        ok = all([settings.NATCASH_PARTNER_CODE, settings.NATCASH_PRIVATE_KEY, settings.NATCASH_FUNCTION_CODE,
                  settings.NATCASH_USERNAME, settings.NATCASH_PASSWORD])
        return (settings.NATCASH_MODE if settings.NATCASH_MODE in NATCASH_HOSTS else "sandbox") if ok else "demo"
    raise MobileMoneyError("Opérateur inconnu")


def overview() -> list[dict]:
    return [{"provider": p, "label": label, "mode": mode(p)} for p, label in PROVIDERS.items()]


def _now() -> datetime:
    return datetime.now(UTC)


def _order_id() -> str:
    # Court et alphanumérique : accepté par MonCash comme par NatCash
    return f"NX{_now().strftime('%y%m%d%H%M%S')}{secrets.token_hex(3).upper()}"


# ---------------------------------------------------------------- MonCash

def _moncash_token() -> str:
    api, _ = MONCASH_HOSTS[mode("moncash")]
    r = httpx.post(f"{api}/oauth/token", auth=(settings.MONCASH_CLIENT_ID, settings.MONCASH_CLIENT_SECRET),
                   data={"scope": "read,write", "grant_type": "client_credentials"},
                   headers={"Accept": "application/json"}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise MobileMoneyError(f"MonCash : authentification refusée ({r.status_code})")
    return r.json()["access_token"]


def _moncash_create(mp: MobilePayment) -> None:
    api, gateway = MONCASH_HOSTS[mp.mode]
    r = httpx.post(f"{api}/v1/CreatePayment", json={"amount": float(mp.amount), "orderId": mp.order_id},
                   headers={"Authorization": f"Bearer {_moncash_token()}", "Accept": "application/json"},
                   timeout=TIMEOUT)
    if r.status_code not in (200, 202):
        raise MobileMoneyError(f"MonCash : création du paiement refusée ({r.status_code})")
    data = r.json()
    token = data["payment_token"]["token"]
    mp.payment_url = f"{gateway}/Payment/Redirect?token={token}"
    mp.raw = {"create": {k: v for k, v in data.items() if k != "payment_token"}}


def _moncash_check(mp: MobilePayment) -> None:
    api, _ = MONCASH_HOSTS[mp.mode]
    r = httpx.post(f"{api}/v1/RetrieveOrderPayment", json={"orderId": mp.order_id},
                   headers={"Authorization": f"Bearer {_moncash_token()}", "Accept": "application/json"},
                   timeout=TIMEOUT)
    if r.status_code == 404:
        return  # le client n'a pas encore payé
    if r.status_code != 200:
        raise MobileMoneyError(f"MonCash : vérification impossible ({r.status_code})")
    pay = r.json().get("payment") or {}
    if str(pay.get("message", "")).lower() == "successful":
        _mark_paid(mp, str(pay.get("transaction_id") or ""), float(pay.get("cost") or 0), pay.get("payer"))
    else:
        mp.message = str(pay.get("message") or "")[:300] or None


# ---------------------------------------------------------------- NatCash

def _nc_hash(*parts) -> str:
    return hashlib.sha256("".join(str(p) for p in parts).encode()).hexdigest()


def _nc_hmac(message: str, key: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def _nc_amount(amount: float) -> str:
    return f"{amount:.2f}".rstrip("0").rstrip(".")


def _natcash_create(mp: MobilePayment, phone: str | None) -> None:
    request_id = str(uuid.uuid4())
    ts = int(time.time() * 1000)
    amount = float(mp.amount)
    access_key = _nc_hash(settings.NATCASH_PRIVATE_KEY, request_id)
    signature = _nc_hmac("".join([access_key, settings.NATCASH_PARTNER_CODE, settings.NATCASH_USERNAME,
                                  settings.NATCASH_PASSWORD, str(ts), request_id, mp.order_id,
                                  _nc_amount(amount)]), settings.NATCASH_PRIVATE_KEY)
    body = {"partnerCode": settings.NATCASH_PARTNER_CODE, "username": settings.NATCASH_USERNAME,
            "password": settings.NATCASH_PASSWORD,
            "callbackUrl": f"{(settings.PUBLIC_API_URL or '').rstrip('/')}/api/v1/payments/mobile/natcash/callback",
            "enableFee": True, "language": "ht", "orderNumber": mp.order_id, "amount": amount,
            "timestamp": ts, "requestId": request_id, "skipPhoneInput": bool(phone), "signature": signature}
    if phone:
        body["msisdn"] = phone
    r = httpx.post(NATCASH_HOSTS[mp.mode] + "credential", json=body, timeout=TIMEOUT)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or data.get("status") != 0:
        raise MobileMoneyError(f"NatCash : création du paiement refusée ({data.get('message') or r.status_code})")
    mp.payment_url = data.get("url")
    if data.get("expiredAt"):
        mp.expires_at = datetime.fromtimestamp(int(data["expiredAt"]) / 1000, UTC)
    mp.raw = {"create": {"code": data.get("code"), "message": data.get("message")}}


def _natcash_check(mp: MobilePayment) -> None:
    request_id = str(uuid.uuid4())
    access_key = _nc_hash(settings.NATCASH_PRIVATE_KEY, request_id)
    signature = _nc_hmac("".join([access_key, settings.NATCASH_PARTNER_CODE, settings.NATCASH_USERNAME,
                                  settings.NATCASH_PASSWORD, mp.order_id, request_id]), settings.NATCASH_PRIVATE_KEY)
    r = httpx.post(NATCASH_HOSTS[mp.mode] + "merchant/checkTransaction", json={
        "requestId": request_id, "username": settings.NATCASH_USERNAME, "password": settings.NATCASH_PASSWORD,
        "partnerCode": settings.NATCASH_PARTNER_CODE, "orderNumber": mp.order_id, "signature": signature},
        timeout=TIMEOUT)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if data.get("status") == 101:      # transaction pas encore créée côté Natcom : le client n'a pas payé
        return
    if r.status_code != 200 or data.get("status") != 0:
        raise MobileMoneyError(f"NatCash : vérification impossible ({data.get('message') or r.status_code})")
    d = data.get("data") or {}
    code = d.get("responseCode")
    if code == 1:
        amount = float(str(d.get("amount", 0)).replace(",", "").replace(" ", "") or 0)
        _mark_paid(mp, str(d.get("transId") or ""), amount, d.get("toPhone"))
    elif code == -1:
        mp.status, mp.message = "failed", "Paiement refusé par NatCash"


def natcash_callback_valid(order_number: str, code: int, signature: str) -> bool:
    """Signature du retour NatCash (clé : function code)."""
    if mode("natcash") == "demo":
        return False
    fc = settings.NATCASH_FUNCTION_CODE
    expected = _nc_hmac(_nc_hash(fc, order_number) + order_number + str(code), fc)
    return hmac.compare_digest(expected, signature or "")


# ---------------------------------------------------------------- parcours commun

def _mark_paid(mp: MobilePayment, transaction_id: str, amount: float, payer) -> None:
    if amount + 0.01 < float(mp.amount):
        mp.status, mp.message = "failed", f"Montant reçu insuffisant : {amount:.2f} HTG"
        return
    mp.status, mp.transaction_id, mp.paid_at = "paid", transaction_id or None, _now()
    mp.payer = _mask(str(payer)) if payer else None
    mp.message = None


def _mask(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return f"•••• {digits[-4:]}" if len(digits) >= 4 else phone


def create(db: Session, tenant_id, user_id, *, provider: str, amount: float, cash_session_id=None,
           phone: str | None = None) -> MobilePayment:
    if provider not in PROVIDERS:
        raise MobileMoneyError("Opérateur inconnu")
    amount = round(float(amount), 2)
    if amount <= 0 or amount > 999_999:
        raise MobileMoneyError("Montant invalide")
    if phone:
        phone = "".join(c for c in phone if c.isdigit())
        if len(phone) == 8:
            phone = "509" + phone
        if not (len(phone) == 11 and phone.startswith("509")):
            raise MobileMoneyError("Numéro haïtien attendu (8 chiffres, ex. 37 00 11 22)")
    mp = MobilePayment(tenant_id=tenant_id, provider=provider, mode=mode(provider), order_id=_order_id(),
                       amount=amount, status="pending", cash_session_id=cash_session_id, created_by=user_id,
                       expires_at=_now() + timedelta(minutes=settings.MOBILE_PAYMENT_TIMEOUT_MINUTES), raw={})
    if mp.mode == "demo":
        mp.payment_url = f"https://demo.neurynex.ht/{provider}/payer/{mp.order_id}"
    else:
        try:
            if provider == "moncash":
                _moncash_create(mp)
            else:
                _natcash_create(mp, phone)
        except httpx.HTTPError as err:
            raise MobileMoneyError(f"{PROVIDERS[provider]} injoignable : vérifiez la connexion internet") from err
    db.add(mp)
    db.flush()
    return mp


def refresh(db: Session, mp: MobilePayment) -> MobilePayment:
    """Interroge l'opérateur tant que le paiement est en attente ; passe en « expiré » après le délai."""
    if mp.status != "pending":
        return mp
    if mp.mode != "demo":
        try:
            (_moncash_check if mp.provider == "moncash" else _natcash_check)(mp)
        except httpx.HTTPError:
            mp.message = "Opérateur injoignable, nouvel essai dans quelques secondes"
    if mp.status == "pending" and mp.expires_at and _now() > mp.expires_at:
        mp.status, mp.message = "expired", "Délai dépassé : le client n'a pas validé le paiement"
    db.flush()
    return mp


def simulate(db: Session, mp: MobilePayment, outcome: str) -> MobilePayment:
    if mp.mode != "demo":
        raise MobileMoneyError("Simulation possible uniquement en mode démonstration")
    if mp.status != "pending":
        raise MobileMoneyError("Ce paiement n'est plus en attente")
    if outcome == "paid":
        _mark_paid(mp, f"DEMO-{secrets.token_hex(4).upper()}", float(mp.amount), "50937001122")
    else:
        mp.status, mp.message = "failed", "Paiement refusé (simulation)"
    db.flush()
    return mp


def cancel(db: Session, mp: MobilePayment) -> MobilePayment:
    if mp.status == "pending":
        mp.status, mp.message = "cancelled", "Annulé à la caisse"
        db.flush()
    return mp


def consume(db: Session, payment_id, *, amount: float, sale_id) -> MobilePayment:
    """Rattache un paiement confirmé à la vente : une seule fois, pour un montant couvert."""
    mp = db.scalar(select(MobilePayment).where(MobilePayment.id == payment_id).with_for_update())
    if not mp:
        raise MobileMoneyError("Paiement mobile introuvable")
    if mp.status != "paid":
        raise MobileMoneyError("Paiement mobile non confirmé par l'opérateur")
    if mp.sale_id and mp.sale_id != sale_id:
        raise MobileMoneyError("Ce paiement mobile a déjà servi pour une autre vente")
    if abs(float(mp.amount) - float(amount)) > 0.01:
        raise MobileMoneyError("Le montant du paiement mobile ne correspond pas au ticket")
    mp.sale_id = sale_id
    db.flush()
    return mp


def as_dict(mp: MobilePayment) -> dict:
    return {"id": str(mp.id), "provider": mp.provider, "provider_label": PROVIDERS[mp.provider], "mode": mp.mode,
            "order_id": mp.order_id, "amount": float(mp.amount), "status": mp.status,
            "payment_url": mp.payment_url, "transaction_id": mp.transaction_id, "payer": mp.payer,
            "message": mp.message, "sale_id": str(mp.sale_id) if mp.sale_id else None,
            "expires_at": mp.expires_at.isoformat() if mp.expires_at else None,
            "paid_at": mp.paid_at.isoformat() if mp.paid_at else None}
