"""Conformité : liste réglementée (DPM/MT + ajouts locaux), registre, contrôles, export."""
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.compliance import ControlledSubstance, ControlledSubstanceEvent
from app.models.medication import Medication
from app.models.user import User
from app.schemas.compliance import AdjustmentIn, EventOut, ReasonIn, SubstanceCreate, SubstanceOut
from app.services import compliance_service as svc
from app.services.dashboard_service import local_now

router = APIRouter(prefix="/compliance", tags=["compliance"])


def _err(e: Exception):
    return HTTPException(status.HTTP_409_CONFLICT, str(e))


@router.get("/checks")
def checks(db: Session = Depends(tenant_db), _: User = Depends(require_permission("compliance.read"))):
    return svc.run_checks(db)


@router.get("/substances", response_model=list[SubstanceOut])
def substances(db: Session = Depends(tenant_db), _: User = Depends(require_permission("compliance.read")),
               include_inactive: bool = True):
    svc.ensure_reference(db)
    stmt = select(ControlledSubstance).order_by(ControlledSubstance.category, ControlledSubstance.name)
    if not include_inactive:
        stmt = stmt.where(ControlledSubstance.is_active.is_(True))
    subs = db.scalars(stmt).all()
    meds = db.scalars(select(Medication).where(Medication.deleted_at.is_(None))).all()
    out = []
    for s in subs:
        linked = [m.name for m in meds if svc.match(m, [s])]
        out.append(SubstanceOut.model_validate(s).model_copy(update={"medications": linked}))
    return out


@router.post("/substances", response_model=SubstanceOut, status_code=201)
def add_substance(payload: SubstanceCreate, db: Session = Depends(tenant_db),
                  user: User = Depends(require_permission("compliance.write"))):
    try:
        s = svc.add_local(db, name=payload.name, category=payload.category, aliases=payload.aliases,
                          reason=payload.reason, user_id=user.id, source=payload.source,
                          reference=payload.reference)
    except svc.ComplianceError as e:
        raise _err(e)
    log_action(db, user, "compliance.substance.add", "controlled_substance", str(s.id), payload.model_dump())
    return s


@router.post("/substances/{substance_id}/deactivate", response_model=SubstanceOut)
def deactivate_substance(substance_id: uuid.UUID, payload: ReasonIn, db: Session = Depends(tenant_db),
                         user: User = Depends(require_permission("compliance.write"))):
    s = db.get(ControlledSubstance, substance_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Substance introuvable")
    try:
        svc.deactivate(db, s, reason=payload.reason, user_id=user.id)
    except svc.ComplianceError as e:
        raise _err(e)
    log_action(db, user, "compliance.substance.deactivate", "controlled_substance", str(s.id), payload.model_dump())
    return s


@router.post("/substances/confirm-reference")
def confirm_reference(payload: ReasonIn, db: Session = Depends(tenant_db),
                      user: User = Depends(require_permission("compliance.write"))):
    n = svc.confirm_reference(db, reference=payload.reason, user_id=user.id)
    log_action(db, user, "compliance.reference.confirm", "controlled_substance", "-", {"reference": payload.reason})
    return {"confirmed": n}


@router.get("/events", response_model=list[EventOut])
def events(db: Session = Depends(tenant_db), _: User = Depends(require_permission("compliance.read")),
           limit: int = Query(50, ge=1, le=500)):
    rows = db.scalars(select(ControlledSubstanceEvent).order_by(ControlledSubstanceEvent.at.desc()).limit(limit)).all()
    users = dict(db.execute(select(User.id, User.full_name)).all())
    subs = dict(db.execute(select(ControlledSubstance.id, ControlledSubstance.name)).all())
    return [EventOut.model_validate(e).model_copy(update={
        "user_name": users.get(e.user_id), "substance_name": subs.get(e.substance_id)}) for e in rows]


@router.post("/medications/{medication_id}/flag")
def flag(medication_id: uuid.UUID, db: Session = Depends(tenant_db),
         user: User = Depends(require_permission("compliance.write"))):
    m = db.get(Medication, medication_id)
    if not m or m.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Médicament introuvable")
    svc.flag_medication(db, m, user_id=user.id)
    log_action(db, user, "compliance.medication.flag", "medication", str(m.id), {})
    return {"medication_id": str(m.id), "is_controlled": True}


@router.get("/register/balances")
def register_balances(db: Session = Depends(tenant_db), _: User = Depends(require_permission("controlled.read"))):
    return svc.balances(db)


@router.post("/register/adjustments", status_code=201)
def register_adjustment(payload: AdjustmentIn, db: Session = Depends(tenant_db),
                        user: User = Depends(require_permission("controlled.write"))):
    try:
        e = svc.adjust(db, medication_id=payload.medication_id, batch_id=payload.batch_id,
                       direction=payload.direction, quantity=payload.quantity, reason=payload.reason,
                       user=user, witness_id=payload.witness_id)
    except svc.ComplianceError as err:
        raise _err(err)
    log_action(db, user, "controlled.register.adjust", "controlled_register", str(e.id), payload.model_dump())
    return {"id": str(e.id)}


@router.get("/register/export")
def register_export(
    db: Session = Depends(tenant_db), user: User = Depends(require_permission("controlled.read")),
    date_from: date | None = Query(None, alias="from"), date_to: date | None = Query(None, alias="to"),
):
    last = date_to or local_now().date()
    first = date_from or (last - timedelta(days=29))
    body = "﻿" + svc.export_csv(db, first, last)   # BOM : accents corrects dans Excel
    log_action(db, user, "controlled.register.export", "controlled_register", "-",
               {"from": first.isoformat(), "to": last.isoformat()})
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="registre-reglementes-{first}-{last}.csv"'})


@router.get("/witnesses")
def witnesses(db: Session = Depends(tenant_db), user: User = Depends(require_permission("controlled.read"))):
    rows = db.scalars(select(User).where(User.is_active.is_(True), User.id != user.id).order_by(User.full_name)).all()
    return [{"id": str(u.id), "name": u.full_name, "roles": u.roles} for u in rows]
