"""Données de démonstration pour le tableau de bord (pharmacie pilote en Haïti).

Usage (dev uniquement) :
    python -m app.services.seed_dashboard_demo <tenant_slug>

Crée une officine + un dépôt, ~15 articles, des lots, du stock et 90 jours
de ventes POS et de délivrances, en gourdes (HTG). Déterministe (graine fixe).
N'efface rien : à lancer sur un tenant de démonstration vide.
"""
from __future__ import annotations

import random
import sys
import uuid
from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.batch import Batch
from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.exchange_rate import ExchangeRate
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.pos import PosPayment, PosSale, PosSaleLine
from app.models.prescription import Prescription
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine
from app.models.product import Product
from app.models.stock import StockItem
from app.models.supplier import Supplier
from app.models.user import User
from app.models.warehouse import Warehouse, WarehouseLocation, WarehouseZone
from app.models.whatsapp import WhatsappChannel
from app.services.dashboard_service import _day_start, local_now

# (code, nom, dosage, réglementé, prix de vente HTG, coût HTG, ventes/jour moyennes)
MEDS = [
    ("PARA500", "Paracétamol", "500 mg", False, 75, 30, 14),
    ("AMOX500", "Amoxicilline", "500 mg", False, 250, 120, 7),
    ("SRO", "Sels de réhydratation orale", "sachet", False, 60, 22, 9),
    ("IBU400", "Ibuprofène", "400 mg", False, 125, 55, 6),
    ("METRO250", "Métronidazole", "250 mg", False, 150, 65, 4),
    ("ALU", "Artéméther/Luméfantrine", "20/120 mg", False, 650, 380, 3),
    ("OMEP20", "Oméprazole", "20 mg", False, 300, 140, 3),
    ("METF500", "Metformine", "500 mg", False, 400, 210, 3),
    ("AMLO5", "Amlodipine", "5 mg", False, 350, 160, 3),
    ("CIPRO500", "Ciprofloxacine", "500 mg", False, 450, 230, 2),
    ("DIAZ5", "Diazépam", "5 mg", True, 300, 120, 1),
    ("TRAM50", "Tramadol", "50 mg", True, 500, 260, 1),
]
PRODUCTS = [
    ("GEL-HA", "Gel hydroalcoolique 100 ml", 200, 90, 4),
    ("SAV-ANT", "Savon antiseptique", 150, 70, 4),
    ("COUCH-M", "Couches bébé taille M (x20)", 1250, 820, 1),
]
PAYMENTS = [("cash", 0.55), ("mobile", 0.30), ("card", 0.10), ("insurance", 0.05)]


def seed_dashboard_demo(db: Session, tenant_id: uuid.UUID, days: int = 90, seed: int = 509) -> None:
    rnd = random.Random(seed)
    now = local_now()
    today = now.date()

    db.add(ExchangeRate(tenant_id=tenant_id, rate_date=today, htg_per_usd=131.5, source="BRH"))

    db.add(WhatsappChannel(tenant_id=tenant_id, provider="demo", ai_mode="auto", is_active=True, pharmacy_info=(
        "Officine centrale, rue Grégoire, Pétion-Ville. Ouvert du lundi au samedi de 8 h à 20 h, "
        "le dimanche de 9 h à 13 h. Livraison à Pétion-Ville et Delmas (250 HTG).")))
    # Deuxième utilisateur : pharmacien, témoin possible des régularisations du registre (Conformité)
    db.add(User(tenant_id=tenant_id, email="pharmacien.demo@example.com", password_hash=hash_password("demo12345"),
                full_name="Pharmacienne Démo", roles=["pharmacist"]))

    whs = []
    for code, name, wtype in (("OFF", "Officine centrale · Pétion-Ville", "main"),
                              ("DEP", "Dépôt Delmas", "reserve")):
        wh = Warehouse(tenant_id=tenant_id, code=code, name=name, type=wtype)
        db.add(wh); db.flush()
        z = WarehouseZone(tenant_id=tenant_id, warehouse_id=wh.id, code="Z1", name="Zone principale")
        db.add(z); db.flush()
        loc = WarehouseLocation(tenant_id=tenant_id, zone_id=z.id, code="L1", name="Rayon 1")
        db.add(loc); db.flush()
        whs.append((wh, loc))
    officine, depot = whs

    catalog = []  # (item_type, id, batch, price, cost, per_day, controlled)
    for code, name, strength, ctrl, price, cost, per_day in MEDS:
        m = Medication(tenant_id=tenant_id, code=code, name=name, strength=strength,
                       is_controlled=ctrl, requires_prescription=ctrl)
        db.add(m); db.flush()
        catalog.append(["medication", m.id, None, price, cost, per_day, ctrl])
    for sku, name, price, cost, per_day in PRODUCTS:
        p = Product(tenant_id=tenant_id, sku=sku, name=name)
        db.add(p); db.flush()
        catalog.append(["product", p.id, None, price, cost, per_day, False])

    # Liste de prix publique : sans prix, un article ne peut pas être vendu en caisse
    from app.models.pricing import PriceList, PriceListItem
    pl = PriceList(tenant_id=tenant_id, name="Prix public", is_active=True)
    db.add(pl); db.flush()
    for t, iid, _, price, cost, *_ in catalog:
        db.add(PriceListItem(price_list_id=pl.id, item_type=t, item_id=iid, price=price,
                             margin_pct=round((price - cost) / price * 100, 2) if price else 0))
    # Articles du jeu de départ (MED-000x…) : prix public à environ 1,6 × leur coût
    for model, t in ((Medication, "medication"), (Product, "product")):
        seen = {c[1] for c in catalog}
        for it in db.scalars(select(model).where(model.tenant_id == tenant_id)).all():
            if it.id in seen:
                continue
            cost = db.scalar(select(Batch.unit_cost).where(Batch.item_id == it.id).limit(1)) or 40
            db.add(PriceListItem(price_list_id=pl.id, item_type=t, item_id=it.id,
                                 price=round(float(cost) * 1.6 + 20, -1), margin_pct=0))
    db.flush()

    # Distributeurs fictifs : chaque lot reçu sur commande garde son fournisseur (traçabilité)
    suppliers = []
    for name in ("Grossiste Delmas (démo)", "Distribution Nord (démo)", "Import Santé Caraïbes (démo)"):
        sp = Supplier(tenant_id=tenant_id, name=name)
        db.add(sp); db.flush()
        suppliers.append(sp)
    receipts = {}
    for k, sp in enumerate(suppliers):
        po = PurchaseOrder(tenant_id=tenant_id, supplier_id=sp.id, order_number=f"BC-09{k + 1}",
                           status="received", order_date=today - timedelta(days=40 + k * 9))
        db.add(po); db.flush()
        gr = GoodsReceipt(tenant_id=tenant_id, purchase_order_id=po.id, warehouse_id=depot[0].id,
                          received_at=today - timedelta(days=33 + k * 9))
        db.add(gr); db.flush()
        receipts[sp.id] = (po, gr)

    for i, item in enumerate(catalog):
        t, iid, _, price, cost, per_day, _ = item
        expiry = today + timedelta(days=rnd.choice([12, 25, 45, 120, 300, 540]) if i % 3 == 0 else rnd.randint(150, 700))
        # 1 lot sur 5 saisi à la main, sans fournisseur (à renseigner depuis l'écran Lots)
        sp = None if i % 5 == 4 else suppliers[i % len(suppliers)]
        b = Batch(tenant_id=tenant_id, item_type=t, item_id=iid, lot_number=f"L{rnd.randint(10000, 99999)}",
                  expiry_date=expiry, unit_cost=cost, supplier_id=sp.id if sp else None)
        db.add(b); db.flush()
        item[2] = b.id
        if sp:
            po, gr = receipts[sp.id]
            qty = per_day * 60
            pol = PurchaseOrderLine(purchase_order_id=po.id, item_type=t, item_id=iid,
                                    quantity_ordered=qty, quantity_received=qty, unit_cost=cost)
            db.add(pol); db.flush()
            db.add(GoodsReceiptLine(receipt_id=gr.id, purchase_order_line_id=pol.id, item_type=t, item_id=iid,
                                    batch_id=b.id, quantity_received=qty, unit_cost=cost))
        on_hand = per_day * rnd.randint(2, 25)
        reorder = per_day * 7
        db.add(StockItem(tenant_id=tenant_id, warehouse_id=officine[0].id, location_id=officine[1].id,
                         item_type=t, item_id=iid, batch_id=b.id, quantity=on_hand, reorder_level=reorder))
        db.add(StockItem(tenant_id=tenant_id, warehouse_id=depot[0].id, location_id=depot[1].id,
                         item_type=t, item_id=iid, batch_id=b.id, quantity=per_day * rnd.randint(20, 60),
                         reorder_level=per_day * 14))

    # Un lot déjà périmé encore en rayon
    t, iid, _, price, cost, *_ = catalog[3]
    old = Batch(tenant_id=tenant_id, item_type=t, item_id=iid, lot_number="L-EXP01",
                expiry_date=today - timedelta(days=4), unit_cost=cost)
    db.add(old); db.flush()
    db.add(StockItem(tenant_id=tenant_id, warehouse_id=officine[0].id, location_id=officine[1].id,
                     item_type=t, item_id=iid, batch_id=old.id, quantity=6))

    patient = Patient(tenant_id=tenant_id, first_name="Marie", last_name="Joseph")
    db.add(patient); db.flush()

    weekday_factor = [1.0, 0.95, 1.0, 1.05, 1.2, 1.35, 0.55]
    for back in range(days - 1, -1, -1):
        d = today - timedelta(days=back)
        day_start = _day_start(d)
        trend = 0.85 + 0.3 * (days - back) / days
        n_sales = int(rnd.gauss(38, 6) * weekday_factor[d.weekday()] * trend)
        open_h, close_h = 8, 20
        for _ in range(max(n_sales, 0)):
            hour = rnd.triangular(open_h, close_h, 11.5)
            when = day_start + timedelta(hours=hour)
            if when > now:
                continue
            picks = rnd.sample([c for c in catalog if not c[6]], k=rnd.choice([1, 1, 2, 2, 3]))
            sale = PosSale(tenant_id=tenant_id, warehouse_id=officine[0].id,
                           sale_number=f"S-{uuid.uuid4().hex[:10]}", sold_at=when, status="completed")
            db.add(sale); db.flush()
            total = 0.0
            for t, iid, bid, price, _cost, *_ in picks:
                q = rnd.choice([1, 1, 1, 2, 2, 3])
                db.add(PosSaleLine(sale_id=sale.id, item_type=t, item_id=iid, batch_id=bid, quantity=q,
                                   unit_price=price, tax_rate=0, line_total=price * q))
                total += price * q
            sale.subtotal = sale.total = total
            method = rnd.choices([m for m, _ in PAYMENTS], weights=[w for _, w in PAYMENTS])[0]
            db.add(PosPayment(sale_id=sale.id, method=method, amount=total, paid_at=when))

        # Délivrances sur ordonnance (dont réglementés)
        for _ in range(rnd.randint(2, 6)):
            when = day_start + timedelta(hours=rnd.uniform(9, 18))
            if when > now:
                continue
            t, iid, bid, price, cost, per_day, ctrl = rnd.choice(catalog[:12])
            rx = Prescription(tenant_id=tenant_id, patient_id=patient.id, issued_date=d, status="dispensed",
                              created_at=when)
            db.add(rx); db.flush()
            q = rnd.choice([1, 2])
            ins = round(price * q * rnd.choice([0, 0, 0.5, 0.8]), 2)
            disp = Dispensing(tenant_id=tenant_id, prescription_id=rx.id, patient_id=patient.id,
                              warehouse_id=officine[0].id, dispensed_at=when, total_amount=price * q,
                              insurance_covered=ins, patient_paid=price * q - ins)
            db.add(disp); db.flush()
            db.add(DispensingLine(dispensing_id=disp.id, item_type=t, item_id=iid, batch_id=bid, quantity=q,
                                  unit_price=price, controlled_flag=ctrl))
            if ctrl:
                db.add(ControlledRegister(tenant_id=tenant_id, medication_id=iid, batch_id=bid, direction="out",
                                          quantity=q, dispensing_id=disp.id, prescription_id=rx.id,
                                          performed_at=when, witness_by=None if back == 0 else uuid.uuid4()))

    for status in ("received", "received", "validated", "partially_dispensed", "received"):
        db.add(Prescription(tenant_id=tenant_id, patient_id=patient.id, issued_date=today, status=status))

    _seed_cash_and_expenses(db, tenant_id, officine[0].id, today, now, days, rnd)

    sup = suppliers[0]
    for n, status in enumerate(("draft", "sent", "sent", "partial", "received")):
        db.add(PurchaseOrder(tenant_id=tenant_id, supplier_id=sup.id, order_number=f"BC-{1001 + n}",
                             status=status, order_date=today - timedelta(days=n * 3)))
    db.flush()


def _seed_cash_and_expenses(db: Session, tenant_id, warehouse_id, today, now, days: int, rnd) -> None:
    """Sessions de caisse des 14 derniers jours (celle du jour reste ouverte) et dépenses courantes."""
    from app.models.finance import CashMovement, CashSession, Expense
    from app.models.pos import CashRegister
    from app.models.user import User
    from app.services import cash_service
    cashier_id = db.scalar(select(User.id).where(User.tenant_id == tenant_id).limit(1))
    reg = CashRegister(tenant_id=tenant_id, name="Caisse principale")
    db.add(reg); db.flush()
    for back in range(13, -1, -1):
        d = today - timedelta(days=back)
        start = _day_start(d)
        sess = CashSession(tenant_id=tenant_id, register_id=reg.id, warehouse_id=warehouse_id, status="open",
                           opening_float=3000, opened_at=start + timedelta(hours=7, minutes=45),
                           opened_by=cashier_id, closed_by=cashier_id if back else None)
        db.add(sess); db.flush()
        db.execute(
            update(PosSale)
            .where(PosSale.warehouse_id == warehouse_id, PosSale.sold_at >= start,
                   PosSale.sold_at < start + timedelta(days=1))
            .values(cash_session_id=sess.id)
        )
        if back == 0:
            reg.is_open = True; reg.opened_at = sess.opened_at; reg.opening_amount = 3000
            continue
        expected = cash_service.summary(db, sess)["expected_cash"]
        if expected > 20000:
            deposit = round(expected * 0.6, -3)
            db.add(CashMovement(tenant_id=tenant_id, session_id=sess.id, direction="out", amount=deposit,
                                reason="Dépôt à la banque"))
            db.flush()
            expected -= deposit
        diff = rnd.choices([0, 0, 0, 0, -50, -100, 25], k=1)[0]
        sess.status = "closed"
        sess.closed_at = start + timedelta(hours=20, minutes=15)
        sess.expected_cash = expected
        sess.counted_cash = expected + diff
        sess.difference = diff
        sess.notes = None if diff == 0 else ("Monnaie rendue en trop" if diff < 0 else "Pièces retrouvées")
        db.flush()  # clôture écrite avant d'ouvrir la session suivante (une seule ouverte par caisse)
    db.flush()

    # Le loyer, l'électricité et la génératrice sont rattachés à l'officine ; salaires et télécom sont communs
    monthly = [("loyer", "Loyer du local", 45000, warehouse_id), ("salaires", "Salaires du personnel", 120000, None),
               ("electricite", "Facture EDH", 8500, warehouse_id), ("telecom", "Internet et téléphone", 2500, None)]
    for back in range(days - 1, -1, -1):
        d = today - timedelta(days=back)
        if d.day == 1 or back == days - 1:
            for cat, desc, amount, site in monthly:
                db.add(Expense(tenant_id=tenant_id, expense_date=d, category=cat, description=desc,
                               amount=amount, payment_method="bank", warehouse_id=site))
        if d.weekday() in (0, 3):
            db.add(Expense(tenant_id=tenant_id, expense_date=d, category="carburant",
                           description="Gazoline pour la génératrice", warehouse_id=warehouse_id,
                           amount=round(rnd.uniform(4500, 7500), -2), payment_method="cash"))
        if d.weekday() == 2:
            db.add(Expense(tenant_id=tenant_id, expense_date=d, category="transport",
                           description="Livraison depuis le dépôt", amount=round(rnd.uniform(1000, 2500), -2),
                           payment_method="mobile"))
    db.flush()


if __name__ == "__main__":  # pragma: no cover
    from app.core.db import SessionLocal
    from app.models.tenant import Tenant

    slug = sys.argv[1]
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if not tenant:
            sys.exit(f"Tenant introuvable : {slug}")
        db.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tenant.id)})
        seed_dashboard_demo(db, tenant.id)
        db.commit()
        print(f"Données de démonstration créées pour {slug}")
