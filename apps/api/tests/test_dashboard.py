"""Tests du tableau de bord (KPI réels, séries, alertes, taux HTG/USD, isolation)."""
import uuid
from datetime import date, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.models.batch import Batch
from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.pos import PosPayment, PosSale, PosSaleLine
from app.models.prescription import Prescription
from app.models.procurement import PurchaseOrder
from app.models.product import Product
from app.models.stock import StockItem
from app.models.supplier import Supplier
from app.models.warehouse import Warehouse, WarehouseLocation, WarehouseZone
from app.services import dashboard_service as svc


def _tenant_id(tokens) -> uuid.UUID:
    payload = jwt.decode(tokens["access_token"], settings.JWT_SECRET, algorithms=[settings.JWT_ALG])
    return uuid.UUID(payload["tid"])


def _sale(db, tid, wh, when, lines, method="cash"):
    """lines = [(item_type, item_id, batch_id, qty, unit_price)] ; pas de taxe."""
    total = sum(q * p for *_, q, p in lines)
    s = PosSale(tenant_id=tid, warehouse_id=wh.id, sale_number=f"S-{uuid.uuid4().hex[:8]}",
                sold_at=when, subtotal=total, total=total, status="completed")
    db.add(s); db.flush()
    for t, i, b, q, p in lines:
        db.add(PosSaleLine(sale_id=s.id, item_type=t, item_id=i, batch_id=b, quantity=q,
                           unit_price=p, tax_rate=0, line_total=q * p))
    db.add(PosPayment(sale_id=s.id, method=method, amount=total))
    return s


@pytest.fixture()
def shop(registered):
    """Officine + dépôt, 2 médicaments (dont 1 réglementé), 1 produit, ventes et alertes connues."""
    _, tokens, headers = registered
    tid = _tenant_id(tokens)
    now = svc.local_now()
    today = now.date()
    today_start = svc._day_start(today)
    mid_today = today_start + (now - today_start) / 2          # toujours « aujourd'hui »
    yesterday = svc._day_start(today - timedelta(days=1)) + (now - today_start) / 4

    db = SessionLocal()
    try:
        officine = Warehouse(tenant_id=tid, code="OFF", name="Officine centrale", type="main")
        depot = Warehouse(tenant_id=tid, code="DEP", name="Dépôt Delmas", type="reserve")
        db.add_all([officine, depot]); db.flush()
        locs = {}
        for wh in (officine, depot):
            z = WarehouseZone(tenant_id=tid, warehouse_id=wh.id, code="Z1", name="Zone 1")
            db.add(z); db.flush()
            loc = WarehouseLocation(tenant_id=tid, zone_id=z.id, code="L1", name="Étagère 1")
            db.add(loc); db.flush()
            locs[wh.id] = loc

        amox = Medication(tenant_id=tid, code="AMOX500", name="Amoxicilline", strength="500 mg")
        diaz = Medication(tenant_id=tid, code="DIAZ5", name="Diazépam", strength="5 mg", is_controlled=True)
        savon = Product(tenant_id=tid, sku="SAV-01", name="Savon antiseptique")
        db.add_all([amox, diaz, savon]); db.flush()

        b_amox = Batch(tenant_id=tid, item_type="medication", item_id=amox.id, lot_number="A1",
                       expiry_date=today + timedelta(days=20), unit_cost=50)
        b_diaz = Batch(tenant_id=tid, item_type="medication", item_id=diaz.id, lot_number="D1",
                       expiry_date=today + timedelta(days=400), unit_cost=100)
        b_savon = Batch(tenant_id=tid, item_type="product", item_id=savon.id, lot_number="S1",
                        expiry_date=today - timedelta(days=3), unit_cost=20)
        db.add_all([b_amox, b_diaz, b_savon]); db.flush()

        # Stock : amox 100 x 50 = 5000 ; diaz 10 x 100 = 1000 (sous le seuil 20) ; savon (dépôt) 5 x 20 = 100
        db.add_all([
            StockItem(tenant_id=tid, warehouse_id=officine.id, location_id=locs[officine.id].id,
                      item_type="medication", item_id=amox.id, batch_id=b_amox.id, quantity=100, reorder_level=10),
            StockItem(tenant_id=tid, warehouse_id=officine.id, location_id=locs[officine.id].id,
                      item_type="medication", item_id=diaz.id, batch_id=b_diaz.id, quantity=10, reorder_level=20),
            StockItem(tenant_id=tid, warehouse_id=depot.id, location_id=locs[depot.id].id,
                      item_type="product", item_id=savon.id, batch_id=b_savon.id, quantity=5),
        ])

        # Ventes : aujourd'hui 2 x amox à 125 + 1 savon à 80 = 330 ; hier 1 amox à 125
        _sale(db, tid, officine, mid_today, [("medication", amox.id, b_amox.id, 2, 125),
                                             ("product", savon.id, b_savon.id, 1, 80)], method="mobile")
        _sale(db, tid, officine, yesterday, [("medication", amox.id, b_amox.id, 1, 125)])
        # Vente annulée : ignorée
        voided = _sale(db, tid, officine, mid_today, [("medication", amox.id, b_amox.id, 10, 125)])
        voided.status = "voided"

        # Délivrance sur ordonnance aujourd'hui : 1 diazépam à 300 (200 assurance + 100 patient)
        patient = Patient(tenant_id=tid, first_name="Jean", last_name="Baptiste")
        db.add(patient); db.flush()
        rx_done = Prescription(tenant_id=tid, patient_id=patient.id, issued_date=today, status="dispensed")
        rx_open = Prescription(tenant_id=tid, patient_id=patient.id, issued_date=today, status="received")
        rx_val = Prescription(tenant_id=tid, patient_id=patient.id, issued_date=today, status="validated")
        db.add_all([rx_done, rx_open, rx_val]); db.flush()
        disp = Dispensing(tenant_id=tid, prescription_id=rx_done.id, patient_id=patient.id,
                          warehouse_id=officine.id, dispensed_at=mid_today, total_amount=300,
                          insurance_covered=200, patient_paid=100)
        db.add(disp); db.flush()
        db.add(DispensingLine(dispensing_id=disp.id, item_type="medication", item_id=diaz.id,
                              batch_id=b_diaz.id, quantity=1, unit_price=300, controlled_flag=True))
        db.add(ControlledRegister(tenant_id=tid, medication_id=diaz.id, batch_id=b_diaz.id,
                                  direction="out", quantity=1, performed_at=mid_today))

        sup = Supplier(tenant_id=tid, name="Pharmadis")
        db.add(sup); db.flush()
        db.add_all([
            PurchaseOrder(tenant_id=tid, supplier_id=sup.id, order_number="PO-1", status="sent", order_date=today),
            PurchaseOrder(tenant_id=tid, supplier_id=sup.id, order_number="PO-2", status="received", order_date=today),
        ])
        db.commit()
        ids = {"tid": tid, "officine": officine.id, "depot": depot.id, "amox": amox.id, "diaz": diaz.id}
    finally:
        db.close()
    return headers, ids


def test_overview_kpis(client, shop):
    headers, ids = shop
    r = client.get("/api/v1/dashboard/overview?days=7", headers=headers)
    assert r.status_code == 200, r.text
    o = r.json()
    k = o["kpis"]

    assert k["sales_today"] == 630.0            # 330 POS + 300 délivrance, vente annulée exclue
    assert k["tickets_today"] == 2
    assert k["avg_basket_today"] == 315.0
    assert k["sales_period"] == 755.0           # + 125 hier
    assert k["stock_value"] == 6100.0
    assert k["active_products"] == 3
    assert k["stockouts"] == 1                  # diazépam 10 <= 20
    assert k["controlled_out_today"] == 1
    # Marge : CA HT 755 ; coût 3x50 + 1x20 + 1x100 = 270 → 64,2 %
    assert k["gross_margin_pct"] == 64.2

    alerts = {a["key"]: a["count"] for a in o["alerts"]}
    assert alerts == {
        "expired": 1, "controlled_without_witness": 1, "out_of_stock": 1,
        "expiring_soon": 1, "prescriptions_to_process": 2, "pending_orders": 1,
    }

    assert len(o["sales_series"]) == 7
    assert o["sales_series"][-1]["revenue"] == 630.0
    assert o["sales_series"][-2]["revenue"] == 125.0
    assert sum(h["revenue"] for h in o["hourly_today"]) == 630.0

    top = o["top_products"]
    assert top[0]["name"] == "Amoxicilline 500 mg" and top[0]["revenue"] == 375.0
    assert any(p["is_controlled"] for p in top)

    mix = {p["method"]: p["amount"] for p in o["payment_mix"]}
    assert mix == {"mobile": 330.0, "cash": 125.0, "insurance": 200.0, "dispensing_patient": 100.0}

    assert [b["lot_number"] for b in o["expiring_batches"]] == ["A1"]
    assert o["expiring_batches"][0]["days_left"] == 20

    whs = {w["code"]: w for w in o["warehouses"]}
    assert whs["OFF"]["stock_value"] == 6000.0 and whs["OFF"]["revenue_period"] == 755.0
    assert whs["DEP"]["stock_value"] == 100.0 and whs["DEP"]["revenue_period"] == 0.0
    assert o["prescriptions"]["by_status"] == {"received": 1, "validated": 1, "partially_dispensed": 0}


def test_overview_filtre_entrepot(client, shop):
    headers, ids = shop
    r = client.get(f"/api/v1/dashboard/overview?days=30&warehouse_id={ids['depot']}", headers=headers)
    assert r.status_code == 200, r.text
    k = r.json()["kpis"]
    assert k["sales_today"] == 0.0
    assert k["stock_value"] == 100.0
    assert k["stockouts"] == 0


def test_periode_invalide(client, shop):
    headers, _ = shop
    assert client.get("/api/v1/dashboard/overview?days=12", headers=headers).status_code == 422


def test_kpis_format_historique(client, shop):
    headers, _ = shop
    r = client.get("/api/v1/dashboard/kpis", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["sales_today"] == 630.0
    assert body["alerts"]["expiring_soon"] == 1
    assert body["meta"]["fictional_kpis"] == []


def test_taux_du_jour(client, shop):
    headers, _ = shop
    r = client.get("/api/v1/dashboard/exchange-rate", headers=headers)
    assert r.json()["source"] == "defaut"
    assert r.json()["htg_per_usd"] == settings.DEFAULT_HTG_PER_USD

    r = client.put("/api/v1/dashboard/exchange-rate", headers=headers,
                   json={"htg_per_usd": 132.75, "source": "BRH"})
    assert r.status_code == 200, r.text
    assert r.json()["htg_per_usd"] == 132.75 and r.json()["is_today"] is True

    # Une seconde saisie le même jour remplace la première
    client.put("/api/v1/dashboard/exchange-rate", headers=headers, json={"htg_per_usd": 133})
    o = client.get("/api/v1/dashboard/overview", headers=headers).json()
    assert o["currency"]["htg_per_usd"] == 133.0

    assert client.put("/api/v1/dashboard/exchange-rate", headers=headers,
                      json={"htg_per_usd": -1}).status_code == 422


def test_isolation_tenant(client, shop, registered_other):
    """Un autre tenant ne voit aucune donnée de la pharmacie."""
    _, _, other_headers = registered_other
    o = client.get("/api/v1/dashboard/overview", headers=other_headers).json()
    assert o["kpis"]["sales_period"] == 0
    assert o["kpis"]["stock_value"] == 0
    assert o["warehouses"] == []
    assert o["alerts"] == []


def test_seed_demo_et_overview(client, registered):
    """Le jeu de démonstration (90 jours) produit un tableau de bord cohérent."""
    from app.services.seed_dashboard_demo import seed_dashboard_demo
    _, tokens, headers = registered
    db = SessionLocal()
    try:
        seed_dashboard_demo(db, _tenant_id(tokens)); db.commit()
    finally:
        db.close()
    o = client.get("/api/v1/dashboard/overview?days=90", headers=headers).json()
    assert len(o["sales_series"]) == 90
    assert o["kpis"]["sales_period"] > 0
    assert 0 < o["kpis"]["gross_margin_pct"] < 100
    assert o["currency"]["source"] == "BRH"
    assert len(o["warehouses"]) == 2
    assert o["alerts"]
