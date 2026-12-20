import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.medication import Medication
from app.models.pos import PosSale
from app.models.product import Product
from app.models.stock import StockItem
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.pos import PosSaleCreate, PosSaleOut, SyncIn
from app.services import cash_service, pos_service, pricing_service
from app.services.search import or_search

router = APIRouter(prefix="/pos", tags=["pos"])


@router.get("/sales", response_model=Page[PosSaleOut])
def list_sales(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(PosSale).where(PosSale.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(PosSale).where(PosSale.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(PosSale.status == status_filter)
        count_stmt = count_stmt.where(PosSale.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(PosSale.sold_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PosSaleOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/sales", response_model=PosSaleOut, status_code=201)
def create_sale(
    payload: PosSaleCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.write")),
):
    if payload.sync_id:
        # Même vente renvoyée (réponse perdue pendant une coupure) : on rend celle déjà enregistrée
        existing = db.scalar(select(PosSale).where(PosSale.sync_id == payload.sync_id))
        if existing:
            return existing
    if payload.cash_session_id:
        try:
            session = cash_service.get_open_session(db, payload.cash_session_id)
        except cash_service.CashError as e:
            raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    try:
        sale = pos_service.create_sale(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id, cashier_id=user.id,
            lines=[l.model_dump() for l in payload.lines],
            payments=[p.model_dump() for p in payload.payments] if payload.payments else None,
            patient_id=payload.patient_id, customer_id=payload.customer_id,
            facility_id=payload.facility_id, discount=payload.discount,
            override_safety=payload.override_safety,
            override_reason=payload.override_reason,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    if payload.cash_session_id:
        sale.cash_session_id = session.id
    if payload.sync_id:
        sale.sync_id = payload.sync_id
    db.flush()

    log_action(db, user, "pos.sale.create", "pos_sale", str(sale.id),
               {"total": float(sale.total)})
    return sale


@router.get("/sales/{sale_id}", response_model=PosSaleOut)
def get_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    return s


@router.post("/sales/{sale_id}/void")
def void_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.refund")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    if s.status != "completed":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {s.status}")
    # (Note : remise en stock non implémentée ici — Phase 3+)
    s.status = "voided"
    log_action(db, user, "pos.sale.void", "pos_sale", str(s.id), {})
    return {"sale_id": str(s.id), "status": "voided"}


@router.get("/catalog")
def till_catalog(
    q: str = Query(..., min_length=1, max_length=100),
    warehouse_id: uuid.UUID | None = None,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
):
    """Recherche pour l'écran de caisse : nom, code, DCI ou code-barres exact.

    Renvoie prix public, TVA, promotion active et stock disponible. Les médicaments
    réglementés ou sur ordonnance sont signalés : ils passent par le circuit Ordonnances.
    """
    term = q.strip()
    out = []
    for item_type, model, code_col, extra in (
        ("medication", Medication, Medication.code, (Medication.dci,)),
        ("product", Product, Product.sku, (Product.brand,)),
    ):
        cond = or_(model.barcode == term, or_search(term, model.name, code_col, *extra))
        items = db.scalars(
            select(model).where(model.deleted_at.is_(None), model.is_active.is_(True), cond)
            .order_by(model.name).limit(12)
        ).all()
        for it in items:
            stock_q = select(func.coalesce(func.sum(StockItem.quantity - StockItem.reserved_quantity), 0)).where(
                StockItem.item_type == item_type, StockItem.item_id == it.id)
            if warehouse_id:
                stock_q = stock_q.where(StockItem.warehouse_id == warehouse_id)
            price = pricing_service.resolve_price(db, item_type, it.id)
            promo = pricing_service.active_promotion(db, item_type, it.id)
            out.append({
                "item_type": item_type, "item_id": it.id, "name": it.name,
                "code": getattr(it, "code", None) or getattr(it, "sku", None),
                "barcode": it.barcode,
                "strength": getattr(it, "strength", None),
                "unit_price": price["unit_price"], "tax_rate": price["tax_rate"],
                "promotion": {"name": promo.name, "type": promo.discount_type,
                              "value": float(promo.discount_value)} if promo else None,
                "available": float(db.scalar(stock_q) or 0),
                "requires_prescription": bool(getattr(it, "requires_prescription", False)),
                "is_controlled": bool(getattr(it, "is_controlled", False)),
                "exact_barcode": it.barcode == term,
            })
    out.sort(key=lambda r: (not r["exact_barcode"], r["name"].lower()))
    return out[:20]


# ---------------------------------------------------------------- caisse hors ligne

OFFLINE_MAX_ITEMS = 5000


@router.get("/offline-pack")
def offline_pack(
    warehouse_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.write")),
):
    """Tout ce dont la caisse a besoin pour vendre pendant une coupure : catalogue vendable avec prix,
    TCA, promotions, stock disponible du point de vente, et en-tête des tickets. Rechargé à chaque
    ouverture de la caisse et toutes les 15 minutes tant que la connexion tient."""
    from datetime import UTC, datetime

    from app.models.tenant import Tenant
    from app.models.warehouse import Warehouse
    from app.services.dashboard_service import current_rate

    wh = db.get(Warehouse, warehouse_id)
    if not wh or wh.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entrepôt introuvable")
    stock = {(t, i): float(q) for t, i, q in db.execute(
        select(StockItem.item_type, StockItem.item_id,
               func.sum(StockItem.quantity - StockItem.reserved_quantity))
        .where(StockItem.warehouse_id == warehouse_id).group_by(StockItem.item_type, StockItem.item_id))}
    items = []
    for item_type, model in (("medication", Medication), ("product", Product)):
        rows = db.scalars(select(model).where(model.deleted_at.is_(None), model.is_active.is_(True))
                          .order_by(model.name).limit(OFFLINE_MAX_ITEMS)).all()
        ids = [r.id for r in rows]
        prices = pricing_service.current_prices(db, item_type, ids)
        promos = pricing_service.current_promotions(db, item_type, ids)
        for it in rows:
            pr = prices.get(it.id)
            promo = promos.get(it.id)
            items.append({
                "item_type": item_type, "item_id": str(it.id), "name": it.name,
                "code": getattr(it, "code", None) or getattr(it, "sku", None), "barcode": it.barcode,
                "dci": getattr(it, "dci", None), "strength": getattr(it, "strength", None),
                "unit_price": pr["price"] if pr else 0.0, "tax_rate": pr["tax_rate"] if pr else 0.0,
                "promotion": {"name": promo.name, "type": promo.discount_type, "value": float(promo.discount_value),
                              "valid_to": promo.valid_to.isoformat() if promo.valid_to else None} if promo else None,
                "available": max(0.0, stock.get((item_type, it.id), 0.0)),
                "requires_prescription": bool(getattr(it, "requires_prescription", False)),
                "is_controlled": bool(getattr(it, "is_controlled", False)),
            })
    tenant = db.get(Tenant, user.tenant_id)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "warehouse": {"id": str(wh.id), "name": wh.name, "code": wh.code, "address": wh.address},
        "pharmacy_name": tenant.name if tenant else "",
        "cashier_name": user.full_name,
        "htg_per_usd": current_rate(db, user.tenant_id)["htg_per_usd"],
        "items": items,
    }


@router.post("/sync")
def sync_offline_sales(
    payload: SyncIn, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.write")),
):
    """Reçoit les ventes faites hors ligne. Idempotent : une vente déjà reçue (même sync_id) n'est
    jamais enregistrée deux fois. Chaque vente est traitée à part : un refus n'empêche pas les autres."""
    from datetime import UTC, datetime, timedelta

    from app.models.finance import CashSession

    now = datetime.now(UTC)
    results = []
    for s in payload.sales:
        existing = db.scalar(select(PosSale).where(PosSale.sync_id == s.sync_id))
        if existing:
            results.append({"sync_id": str(s.sync_id), "status": "duplicate", "sale_id": str(existing.id),
                            "sale_number": existing.sale_number, "warnings": existing.sync_warnings or []})
            continue
        sp = db.begin_nested()
        try:
            for ln in s.lines:
                it = db.get(Medication if ln.item_type == "medication" else Product, ln.item_id)
                if not it:
                    raise ValueError("Article inconnu")
                if ln.item_type == "medication" and (it.is_controlled or it.requires_prescription):
                    raise ValueError(f"{it.name} ne se vend pas en caisse (ordonnance ou réglementé)")
            sold_at = s.sold_at if s.sold_at.tzinfo else s.sold_at.replace(tzinfo=UTC)
            warnings = []
            if sold_at > now + timedelta(minutes=10):
                warnings.append("Heure de la caisse en avance : vente datée de la synchronisation")
                sold_at = now
            session_id = s.cash_session_id
            if session_id:
                cs = db.get(CashSession, session_id)
                if not cs:
                    session_id = None
                elif cs.status != "open":
                    warnings.append("Session de caisse clôturée avant la synchronisation : vente hors session, "
                                    "à reprendre dans le comptage")
                    session_id = None
            sale = pos_service.create_sale(
                db, user.tenant_id, warehouse_id=s.warehouse_id, cashier_id=user.id,
                lines=[{"item_type": ln.item_type, "item_id": ln.item_id, "quantity": ln.quantity}
                       for ln in s.lines],
                payments=[p.model_dump() | {"mobile_payment_id": None} for p in s.payments],
                discount=s.discount,
                offline={"sync_id": s.sync_id, "sale_number": s.sale_number, "sold_at": sold_at,
                         "prices": [{"unit_price": ln.unit_price, "tax_rate": ln.tax_rate, "discount": ln.discount}
                                    for ln in s.lines]},
            )
            sale.cash_session_id = session_id
            sale.sync_warnings = warnings + list(sale.sync_warnings or [])
            paid = sum(p.amount for p in s.payments)
            if paid + 0.01 < float(sale.total):
                sale.sync_warnings = sale.sync_warnings + [f"Payé {paid:.2f} HTG pour un total de {float(sale.total):.2f} HTG"]
            db.flush()
            sp.commit()
            log_action(db, user, "pos.sale.sync", "pos_sale", str(sale.id),
                       {"total": float(sale.total), "sold_at": sold_at.isoformat(),
                        "warnings": len(sale.sync_warnings)})
            results.append({"sync_id": str(s.sync_id), "status": "created", "sale_id": str(sale.id),
                            "sale_number": sale.sale_number, "warnings": sale.sync_warnings})
        except (ValueError, cash_service.CashError) as err:
            sp.rollback()
            results.append({"sync_id": str(s.sync_id), "status": "rejected", "error": str(err)})
    return {"results": results,
            "created": sum(1 for r in results if r["status"] == "created"),
            "duplicates": sum(1 for r in results if r["status"] == "duplicate"),
            "rejected": sum(1 for r in results if r["status"] == "rejected")}
