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

from sqlalchemy import func, select, text, update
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
PRESCRIBERS = ["Dr Jean-Baptiste", "Dr Pierre-Louis", "Dr Toussaint", "Dr Célestin"]
PAYMENTS = [("cash", 0.55), ("mobile", 0.30), ("card", 0.10), ("insurance", 0.05)]


def seed_dashboard_demo(db: Session, tenant_id: uuid.UUID, days: int = 90, seed: int = 509) -> None:
    rnd = random.Random(seed)
    now = local_now()
    today = now.date()

    db.add(ExchangeRate(tenant_id=tenant_id, rate_date=today, htg_per_usd=131.5, source="BRH"))

    channel = WhatsappChannel(tenant_id=tenant_id, provider="demo", ai_mode="auto", is_active=True, pharmacy_info=(
        "Officine centrale, rue Grégoire, Pétion-Ville. Ouvert du lundi au samedi de 8 h à 20 h, "
        "le dimanche de 9 h à 13 h. Livraison à Pétion-Ville et Delmas (250 HTG)."))
    db.add(channel)
    admin_id = db.scalar(select(User.id).where(User.tenant_id == tenant_id).limit(1))
    # Deuxième utilisateur : pharmacien, témoin possible des régularisations du registre (Conformité)
    pharmacist = User(tenant_id=tenant_id, email="pharmacien.demo@example.com", password_hash=hash_password("demo12345"),
                      full_name="Pharmacienne Démo", roles=["pharmacist"])
    db.add(pharmacist); db.flush()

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
                              created_at=when - timedelta(minutes=20), prescriber_name=rnd.choice(PRESCRIBERS),
                              validated_by=pharmacist.id, validated_at=when - timedelta(minutes=10))
            db.add(rx); db.flush()
            q = rnd.choice([1, 2])
            ins = round(price * q * rnd.choice([0, 0, 0.5, 0.8]), 2)
            disp = Dispensing(tenant_id=tenant_id, prescription_id=rx.id, patient_id=patient.id,
                              warehouse_id=officine[0].id, dispensed_at=when, total_amount=price * q,
                              dispensed_by=pharmacist.id,
                              insurance_covered=ins, patient_paid=price * q - ins)
            db.add(disp); db.flush()
            db.add(DispensingLine(dispensing_id=disp.id, item_type=t, item_id=iid, batch_id=bid, quantity=q,
                                  unit_price=price, controlled_flag=ctrl))
            if ctrl:
                db.add(ControlledRegister(tenant_id=tenant_id, medication_id=iid, batch_id=bid, direction="out",
                                          quantity=q, dispensing_id=disp.id, prescription_id=rx.id,
                                          performed_at=when, performed_by=pharmacist.id,
                                          patient_id=patient.id))

    for status in ("received", "received", "validated", "partially_dispensed", "received"):
        db.add(Prescription(tenant_id=tenant_id, patient_id=patient.id, issued_date=today, status=status))

    _seed_cash_and_expenses(db, tenant_id, officine[0].id, today, now, days, rnd)

    _seed_report_samples(db, tenant_id, today, now, catalog, suppliers, officine, depot, patient, channel,
                         admin_id, pharmacist.id, rnd)


def _seed_report_samples(db: Session, tenant_id, today, now, catalog, suppliers, officine, depot, patient, channel,
                         admin_id, pharmacist_id, rnd) -> None:
    """Quelques données pour que chaque rapport du catalogue ait un contenu en démonstration."""
    from app.models.inventory import PhysicalInventory, PhysicalInventoryLine
    from app.models.pharmacovigilance import AdverseEvent
    from app.models.return_disposal import Disposal
    from app.models.safety import Allergy, SafetyCheck
    from app.models.transfer import Transfer, TransferLine
    from app.models.whatsapp import WhatsappConversation, WhatsappMessage, WhatsappRequest

    # Commandes récentes, avec lignes : une partielle, une reçue avec un écart de prix
    for n, status in enumerate(("draft", "sent", "sent", "partial", "received")):
        sp = suppliers[n % len(suppliers)]
        po = PurchaseOrder(tenant_id=tenant_id, supplier_id=sp.id, order_number=f"BC-{1001 + n}", status=status,
                           order_date=today - timedelta(days=4 + n * 3), expected_date=today - timedelta(days=n))
        db.add(po); db.flush()
        total = 0.0
        gr = None
        if status in ("partial", "received"):
            gr = GoodsReceipt(tenant_id=tenant_id, purchase_order_id=po.id, warehouse_id=depot[0].id,
                              received_at=po.order_date + timedelta(days=2 + n))
            db.add(gr); db.flush()
        for t, iid, bid, _price, cost, per_day, ctrl in catalog[n:n + 3]:
            if ctrl:
                continue
            qty = per_day * 30
            got = qty if status == "received" else qty // 2 if status == "partial" else 0
            pol = PurchaseOrderLine(purchase_order_id=po.id, item_type=t, item_id=iid, quantity_ordered=qty,
                                    quantity_received=got, unit_cost=cost)
            db.add(pol); db.flush()
            total += qty * cost
            if gr and got:
                db.add(GoodsReceiptLine(receipt_id=gr.id, purchase_order_line_id=pol.id, item_type=t, item_id=iid,
                                        batch_id=bid, quantity_received=got,
                                        unit_cost=cost * 1.08 if status == "received" else cost))
        po.total_amount = total

    # Transferts du dépôt vers l'officine : un reçu avec un manquant, un en transit
    para, amox = catalog[0], catalog[1]
    tr = Transfer(tenant_id=tenant_id, type="inter_facility", from_warehouse_id=depot[0].id,
                  to_warehouse_id=officine[0].id, status="received", requested_by=admin_id,
                  shipped_at=now - timedelta(days=6), received_at=now - timedelta(days=5),
                  created_at=now - timedelta(days=7))
    db.add(tr); db.flush()
    db.add(TransferLine(transfer_id=tr.id, item_type="medication", item_id=para[1], batch_id=para[2],
                        quantity=120, quantity_received=118))
    db.add(TransferLine(transfer_id=tr.id, item_type="medication", item_id=amox[1], batch_id=amox[2],
                        quantity=60, quantity_received=60))
    tr2 = Transfer(tenant_id=tenant_id, type="inter_facility", from_warehouse_id=depot[0].id,
                   to_warehouse_id=officine[0].id, status="in_transit", requested_by=admin_id,
                   shipped_at=now - timedelta(days=4), created_at=now - timedelta(days=4, hours=2))
    db.add(tr2); db.flush()
    db.add(TransferLine(transfer_id=tr2.id, item_type="medication", item_id=catalog[2][1], batch_id=catalog[2][2],
                        quantity=90))

    # Inventaire validé de l'officine avec quelques écarts
    inv = PhysicalInventory(tenant_id=tenant_id, warehouse_id=officine[0].id, status="validated",
                            started_at=now - timedelta(days=10, hours=3), validated_at=now - timedelta(days=10),
                            validated_by=pharmacist_id)
    db.add(inv); db.flush()
    for (t, iid, bid, *_), theo, counted in zip(catalog[:6], (80, 40, 55, 30, 20, 12), (78, 40, 55, 31, 17, 12), strict=True):
        db.add(PhysicalInventoryLine(inventory_id=inv.id, location_id=officine[1].id, item_type=t, item_id=iid,
                                     batch_id=bid, theoretical_qty=theo, counted_qty=counted, variance=counted - theo))

    # Destruction de produits abîmés
    db.add(Disposal(tenant_id=tenant_id, batch_id=catalog[4][2], warehouse_id=officine[0].id, quantity=3,
                    reason="Emballage endommagé", method="Incinération (prestataire agréé)",
                    disposed_at=now - timedelta(days=3), disposed_by=pharmacist_id, witness_by=admin_id))

    # Pharmacovigilance, allergie et contrôles de sécurité
    tram = next(c for c in catalog if c[6] and c[5] == 1 and c[3] == 500)
    db.add(AdverseEvent(tenant_id=tenant_id, patient_id=patient.id, medication_id=amox[1], batch_id=amox[2],
                        description="Éruption cutanée deux jours après le début du traitement.", severity="moderate",
                        reported_at=now - timedelta(days=8), reported_by=pharmacist_id, status="submitted",
                        regulatory_ref="DPM-PV-2026-0142"))
    db.add(AdverseEvent(tenant_id=tenant_id, patient_id=patient.id, medication_id=tram[1], batch_id=tram[2],
                        description="Somnolence importante et nausées.", severity="severe",
                        reported_at=now - timedelta(days=2), reported_by=pharmacist_id, status="draft"))
    db.add(Allergy(tenant_id=tenant_id, patient_id=patient.id, allergen="Pénicillines", reaction="Urticaire",
                   severity="moderate"))
    recent = db.execute(select(Dispensing.id, Dispensing.dispensed_at, DispensingLine.item_id)
                        .join(DispensingLine, DispensingLine.dispensing_id == Dispensing.id)
                        .where(Dispensing.tenant_id == tenant_id, Dispensing.dispensed_at >= now - timedelta(days=20))
                        ).all()
    for did, at, iid in recent:
        if iid == amox[1]:
            db.add(SafetyCheck(tenant_id=tenant_id, dispensing_id=did, check_type="allergy", result="warn",
                               details={"medication_id": str(iid), "medication_name": "Amoxicilline",
                                        "allergen": "Pénicillines", "reaction": "Urticaire", "severity": "moderate"},
                               acknowledged_by=pharmacist_id, acknowledged_at=at, created_at=at,
                               note="Allergie ancienne, prescripteur joint par téléphone"))
        elif iid == tram[1]:
            db.add(SafetyCheck(tenant_id=tenant_id, dispensing_id=did, check_type="controlled", result="warn",
                               details={"medication_id": str(iid), "name": "Tramadol", "requires_prescription": True},
                               acknowledged_by=pharmacist_id, acknowledged_at=at, created_at=at))
        else:
            db.add(SafetyCheck(tenant_id=tenant_id, dispensing_id=did, check_type="allergy", result="pass",
                               details={}, created_at=at))

    # WhatsApp : une conversation traitée par l'assistant, une transférée au pharmacien
    for k, (name, phone, status, reason, lines) in enumerate((
        ("Jacqueline", "+50937001122", "ai", None,
         [("in", "customer", "Bonjou, èske nou gen Paracétamol 500 ?"),
          ("out", "ai", "Bonjou ! Wi, nou genyen Paracétamol 500 mg. Ou ka pase chèche l jodi a.")]),
        ("Ricardo", "+50938004455", "human", "Demande de renouvellement d'un médicament sur ordonnance",
         [("in", "customer", "Je voudrais renouveler mon ordonnance de Tramadol."),
          ("out", "ai", "Je transmets votre demande au pharmacien, qui vous répondra rapidement."),
          ("out", "staff", "Bonjour, merci de passer avec votre ordonnance originale.")]),
    )):
        start = now - timedelta(hours=5 - k * 2)
        conv = WhatsappConversation(tenant_id=tenant_id, channel_id=channel.id, wa_phone=phone, contact_name=name,
                                    status=status, handoff_reason=reason, last_message_at=start)
        db.add(conv); db.flush()
        for j, (direction, author, body) in enumerate(lines):
            db.add(WhatsappMessage(tenant_id=tenant_id, conversation_id=conv.id, direction=direction, author=author,
                                   body=body, status="received" if direction == "in" else "sent",
                                   created_at=start + timedelta(minutes=j * 3)))
        conv.last_message_at = start + timedelta(minutes=(len(lines) - 1) * 3)
        if status == "human":
            db.add(WhatsappRequest(tenant_id=tenant_id, conversation_id=conv.id, kind="renewal",
                                   items=[{"name": "Tramadol 50 mg", "quantity": 1}], needs_prescription=True))

    # Registre des réglementés : écriture d'ouverture (stock initial), avec témoin
    db.flush()
    for _t, iid, bid, *_rest, ctrl in catalog:
        if not ctrl:
            continue
        on_hand = float(db.scalar(select(func.coalesce(func.sum(StockItem.quantity), 0))
                                  .where(StockItem.batch_id == bid)) or 0)
        out = float(db.scalar(select(func.coalesce(func.sum(ControlledRegister.quantity), 0))
                              .where(ControlledRegister.batch_id == bid, ControlledRegister.direction == "out")) or 0)
        db.add(ControlledRegister(tenant_id=tenant_id, medication_id=iid, batch_id=bid, direction="in",
                                  quantity=on_hand + out, performed_by=admin_id, witness_by=pharmacist_id,
                                  performed_at=_day_start(today - timedelta(days=95)),
                                  notes="Régularisation : ouverture du registre (stock initial, démonstration)"))
    db.flush()


def _seed_cash_and_expenses(db: Session, tenant_id, warehouse_id, today, now, days: int, rnd) -> None:
    """Sessions de caisse des 14 derniers jours (celle du jour reste ouverte) et dépenses courantes."""
    from app.models.finance import CashMovement, CashSession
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

    _seed_expenses(db, tenant_id, warehouse_id, cashier_id, today, days, rnd)


def _seed_expenses(db: Session, tenant_id, warehouse_id, user_id, today, days: int, rnd) -> None:
    """Module Dépenses : bénéficiaires, récurrences (loyer, salaires, abonnements), dépenses variables,
    quelques impayées, une en attente de validation, un doublon à repérer, budgets de l'année."""
    from datetime import UTC, datetime

    from app.models.expense import (
        ExpenseBudget,
        ExpenseCategory,
        ExpensePayment,
        ExpenseRecurrence,
        Payee,
    )
    from app.models.finance import Expense
    from app.services import expense_service as xs

    xs.ensure_setup(db, tenant_id)
    st = xs.settings_for(db, tenant_id)
    st.approval_threshold, st.receipt_required_above = 25000, 15000
    sub = {c.name: c.id for c in db.scalars(select(ExpenseCategory).where(ExpenseCategory.parent_id.is_not(None)))}
    payees = {}
    for name, kind in [("M. Jean-Baptiste (propriétaire)", "person"), ("Personnel de l'officine", "employee"),
                       ("EDH", "company"), ("Digicel Business", "company"), ("Sécurité Plus SA", "company"),
                       ("Station Total Delmas", "company"), ("Cabinet Comptable Pierre", "company"),
                       ("DGI", "administration"), ("Froid Service", "company"), ("Transport Ti Mak", "person")]:
        p = Payee(tenant_id=tenant_id, name=name, kind=kind)
        db.add(p)
        db.flush()
        payees[name] = p.id
    first = today - timedelta(days=days - 1)
    start = first.replace(day=1)
    recs = [
        ("Loyer de l'officine", "location", "Loyer", "M. Jean-Baptiste (propriétaire)", 80000, "HTG", warehouse_id, 5),
        ("Salaires du personnel", "personnel", "Salaires", "Personnel de l'officine", 150000, "HTG", None, 0),
        ("Internet et téléphone", "telecom", "Internet", "Digicel Business", 6500, "HTG", None, 10),
        ("Gardiennage", "securite", "Gardiennage", "Sécurité Plus SA", 18000, "HTG", warehouse_id, 10),
        ("Logiciel de gestion", "numerique", "Logiciels", None, 99, "USD", None, 0),
        ("Honoraires du comptable", "services_pro", "Comptable", "Cabinet Comptable Pierre", 12000, "HTG", None, 15),
    ]
    for desc, cat, sname, payee, amount, cur, site, due in recs:
        db.add(ExpenseRecurrence(tenant_id=tenant_id, description=desc, category=cat, subcategory_id=sub.get(sname),
                                 payee_id=payees.get(payee), warehouse_id=site, amount_currency=amount, currency=cur,
                                 nature="fixed", payment_method="bank", frequency="monthly", start_date=start,
                                 next_date=start, due_days=due, auto_validate=True, created_by=user_id))
    db.flush()
    xs.generate_due(db, tenant_id, today)

    def add(d, cat, sname, desc, amount, payee=None, method="cash", site=warehouse_id, nature=None):
        e = xs.create(db, tenant_id, None, {"expense_date": d, "category": cat, "subcategory_id": sub.get(sname),
                                            "description": desc, "amount": amount, "payee_id": payees.get(payee),
                                            "payment_method": method, "warehouse_id": site, "nature": nature},
                      submit=False)
        e.status, e.created_by, e.approved_at = "validated", user_id, datetime.now(UTC)
        return e

    for back in range(days - 1, -1, -1):
        d = today - timedelta(days=back)
        if d.weekday() in (0, 3):    # carburant de la génératrice, plus cher en été
            add(d, "energie", "Carburant", "Gazoline pour la génératrice",
                round(rnd.uniform(5500, 8500) * (1.25 if d.month in (6, 7, 8) else 1), -2), "Station Total Delmas")
        if d.weekday() == 2:
            add(d, "transport", "Livraison", "Livraison depuis le dépôt", round(rnd.uniform(1200, 2800), -2),
                "Transport Ti Mak", "moncash")
        if d.day == 8:
            add(d, "energie", "Électricité", "Facture EDH", round(rnd.uniform(7000, 11000), -2), "EDH", "bank")
            add(d, "administration", "Fournitures", "Sacs, papier thermique, stylos", round(rnd.uniform(2500, 5000), -2))
        if d.day == 20:
            add(d, "maintenance", "Climatiseurs", "Entretien des climatiseurs", 6500, "Froid Service", "moncash")
    # Événements du mois en cours : réparation du réfrigérateur (montant inhabituel), doublon, taxe à payer
    add(today - timedelta(days=3), "maintenance", "Réfrigérateurs", "Réparation du réfrigérateur des vaccins", 32000,
        "Froid Service", "bank")
    add(today - timedelta(days=2), "transport", "Livraison", "Livraison urgente", 2500, "Transport Ti Mak", "moncash")
    add(today - timedelta(days=1), "transport", "Livraison", "Livraison urgente", 2500, "Transport Ti Mak", "moncash")
    patente = add(today - timedelta(days=12), "taxes", "Licences", "Patente annuelle", 35000, "DGI", "bank",
                  site=None)
    patente.due_date = today + timedelta(days=4)
    db.flush()

    # Règlements : tout ce qui est échu avant ce mois est payé ; ce mois-ci, une partie reste à payer
    month_start = today.replace(day=1)
    for e in db.scalars(select(Expense).where(Expense.tenant_id == tenant_id, Expense.status == "validated",
                                              Expense.deleted_at.is_(None))):
        if e.id == patente.id:
            continue
        keep_open = e.description in ("Réparation du réfrigérateur des vaccins", "Honoraires du comptable")
        if e.expense_date < month_start or (e.category != "personnel" and not keep_open):
            method = e.payment_method
            src = {"cash": "other", "moncash": "mobile_wallet"}.get(method, "bank")
            db.add(ExpensePayment(tenant_id=tenant_id, expense_id=e.id, paid_on=e.expense_date, amount=e.amount,
                                  amount_currency=e.amount_currency, currency=e.currency,
                                  exchange_rate=e.exchange_rate, method=method, source=src, created_by=user_id))
            e.paid_amount, e.payment_date, e.status = e.amount, e.expense_date, "paid"
        elif e.category == "personnel":
            half = round(float(e.amount) / 2, 2)
            db.add(ExpensePayment(tenant_id=tenant_id, expense_id=e.id, paid_on=e.expense_date, amount=half,
                                  amount_currency=half, method="bank", source="bank", source_label="Unibank",
                                  created_by=user_id))
            e.paid_amount, e.payment_date, e.status = half, e.expense_date, "partial"
    # Justificatifs de démonstration (reçus PDF) pour les dépenses fixes déjà payées
    import io

    from reportlab.pdfgen import canvas

    from app.models.expense import ExpenseAttachment
    db.flush()
    for e in db.scalars(select(Expense).where(Expense.tenant_id == tenant_id, Expense.recurrence_id.is_not(None),
                                              Expense.status == "paid")):
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(72, 760, "REÇU (démonstration)")
        c.setFont("Helvetica", 11)
        for k, line in enumerate([f"N° {e.number}", e.description, f"Date : {e.expense_date:%d/%m/%Y}",
                                  f"Montant : {float(e.amount_currency):,.2f} {e.currency}".replace(",", " ")]):
            c.drawString(72, 730 - k * 18, line)
        c.save()
        db.add(ExpenseAttachment(tenant_id=tenant_id, expense_id=e.id, filename=f"recu-{e.number}.pdf",
                                 content_type="application/pdf", size=len(buf.getvalue()), data=buf.getvalue(),
                                 uploaded_by=user_id))
    # Une dépense au-dessus du seuil attend la validation du titulaire
    pend = xs.create(db, tenant_id, None, {"expense_date": today, "category": "marketing", "description":
                                           "Campagne radio pour la journée santé", "amount": 28000,
                                           "payment_method": "bank", "warehouse_id": warehouse_id}, submit=False)
    pend.status, pend.created_by, pend.submitted_at = "pending", user_id, datetime.now(UTC)
    db.flush()

    # Budgets de l'année : un peu au-dessus de la moyenne observée, énergie volontairement serrée
    # Moyenne des mois complets (le premier mois de l'historique est partiel), énergie volontairement serrée
    tight = {"energie": 0.9}
    full = [xs.add_months(month_start, -i) for i in (1, 2)]
    totals = xs._monthly_totals(db, full[-1], month_start - timedelta(days=1))
    avg: dict = {}
    for d0 in full:
        for c, a in totals.get((d0.year, d0.month), {}).items():
            avg[c] = avg.get(c, 0.0) + a / len(full)
    for m in range(1, 13):
        for c, a in avg.items():
            db.add(ExpenseBudget(tenant_id=tenant_id, year=today.year, month=m, category=c,
                                 amount=round(a * tight.get(c, 1.1), -3)))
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
