from datetime import date

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.customer import Customer
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.tenant import Tenant
from app.models.user import User

DEMO_MEDICATIONS = [
    ("MED-0001", "Paracétamol 500mg", "paracetamol", "comprimé", "500mg", "N02BE01", False, False),
    ("MED-0002", "Ibuprofène 400mg", "ibuprofen", "comprimé", "400mg", "M01AE01", False, False),
    ("MED-0003", "Amoxicilline 1g", "amoxicillin", "comprimé", "1g", "J01CA04", False, True),
    ("MED-0004", "Morphine 10mg", "morphine", "comprimé", "10mg", "N02AA01", True, True),
    ("MED-0005", "Salbutamol 100µg", "salbutamol", "aérosol", "100µg", "R03AC02", False, True),
    ("MED-0006", "Oméprazole 20mg", "omeprazole", "gélule", "20mg", "A02BC01", False, True),
    ("MED-0007", "Metformine 850mg", "metformin", "comprimé", "850mg", "A10BA02", False, True),
    ("MED-0008", "Amlodipine 5mg", "amlodipine", "comprimé", "5mg", "C08CA01", False, True),
    ("MED-0009", "Diazépam 10mg", "diazepam", "comprimé", "10mg", "N05BA01", True, True),
    ("MED-0010", "Artéméther/Luméfantrine", "artemether-lumefantrine", "comprimé", "20/120mg", "P01BF01", False, True),
]

DEMO_PRODUCTS = [
    ("P-0001", "Gel hydroalcoolique 250ml", "Hygiène", "Anios"),
    ("P-0002", "Masques chirurgicaux (boîte 50)", "Hygiène", "Medline"),
    ("P-0003", "Thermomètre électronique", "Dispositifs", "Braun"),
    ("P-0004", "Tensiomètre bras", "Dispositifs", "Omron"),
    ("P-0005", "Crème solaire SPF50", "Parapharmacie", "La Roche-Posay"),
    ("P-0006", "Vitamine C 1000mg", "Compléments", "UPSA"),
    ("P-0007", "Sérum physiologique 5ml", "Hygiène", "Gilbert"),
    ("P-0008", "Pansements assortis", "Premiers soins", "Urgo"),
]

DEMO_PATIENTS = [
    ("Jean", "Dupont", date(1980, 5, 12), "M", "+50912345678", "jean.dupont@example.com"),
    ("Marie", "Curie", date(1975, 11, 7), "F", "+50912345679", "marie.curie@example.com"),
    ("Paul", "Martin", date(1992, 3, 22), "M", "+50912345680", "paul.martin@example.com"),
    ("Sophie", "Bernard", date(1988, 9, 30), "F", "+50912345681", "sophie.bernard@example.com"),
    ("Luc", "Moreau", date(2001, 1, 15), "M", "+50912345682", "luc.moreau@example.com"),
]

DEMO_SUPPLIERS = [
    ("Grossiste Central", "M. Pierre", "+50911111111", "contact@central.ht", 30, 3),
    ("Pharma Distribution", "Mme. Claire", "+50922222222", "sales@pharmadist.ht", 45, 5),
    ("MedSupply International", "M. Rony", "+50933333333", "info@medsupply.ht", 60, 10),
]

DEMO_CUSTOMERS = [
    ("Clinique Saint-Joseph", "company", "+50944444444", "achats@stjoseph.ht"),
    ("Hôpital de Port-au-Prince", "company", "+50955555555", "pharmacie@hpp.ht"),
    ("M. Robert", "individual", "+50966666666", None),
]


def seed_demo(db: Session, tenant_slug: str = "demo") -> dict:
    """Crée un tenant de démo avec ses données si absent. Idempotent."""
    existing = db.query(Tenant).filter(Tenant.slug == tenant_slug).first()
    if existing:
        return {"tenant_id": str(existing.id), "created": False, "message": "Tenant déjà existant"}

    tenant = Tenant(name="Pharmacie Démo", slug=tenant_slug)
    db.add(tenant)
    db.flush()

    admin = User(
        tenant_id=tenant.id,
        email="admin.demo@example.com",
        password_hash=hash_password("demo12345"),
        full_name="Admin Démo",
        roles=["admin"],
    )
    db.add(admin)
    db.flush()

    suppliers = []
    for name, contact, phone, email, pay, lead in DEMO_SUPPLIERS:
        sp = Supplier(
            tenant_id=tenant.id, name=name, contact_name=contact, phone=phone,
            email=email, payment_terms_days=pay, lead_time_days=lead, is_active=True,
        )
        db.add(sp)
        suppliers.append(sp)
    db.flush()

    # Fournisseur habituel de chaque article (réparti entre les fournisseurs de démo)
    for i, (code, name, dci, form, strength, atc, controlled, rx) in enumerate(DEMO_MEDICATIONS):
        db.add(Medication(
            tenant_id=tenant.id, code=code, name=name, dci=dci, form=form,
            strength=strength, atc_code=atc, is_controlled=controlled,
            requires_prescription=rx, default_tax_rate=5, is_active=True,
            default_supplier_id=suppliers[i % len(suppliers)].id,
        ))

    for i, (sku, name, cat, brand) in enumerate(DEMO_PRODUCTS):
        db.add(Product(
            tenant_id=tenant.id, sku=sku, name=name, category=cat,
            brand=brand, default_tax_rate=10, is_active=True,
            default_supplier_id=suppliers[i % len(suppliers)].id,
        ))

    for first, last, dob, gender, phone, email in DEMO_PATIENTS:
        db.add(Patient(
            tenant_id=tenant.id, first_name=first, last_name=last, dob=dob,
            gender=gender, phone=phone, email=email, consent_flags={},
        ))

    for name, typ, phone, email in DEMO_CUSTOMERS:
        db.add(Customer(
            tenant_id=tenant.id, name=name, type=typ, phone=phone, email=email,
        ))

    db.commit()
    return {
        "tenant_id": str(tenant.id),
        "slug": tenant_slug,
        "admin_email": "admin.demo@example.com",
        "admin_password": "demo12345",
        "created": True,
        "counts": {
            "medications": len(DEMO_MEDICATIONS),
            "products": len(DEMO_PRODUCTS),
            "patients": len(DEMO_PATIENTS),
            "suppliers": len(DEMO_SUPPLIERS),
            "customers": len(DEMO_CUSTOMERS),
        },
    }


def seed_demo_second(db: Session) -> dict:
    """Second tenant avec peu de données, pour tester l'isolation."""
    slug = "demo2"
    existing = db.query(Tenant).filter(Tenant.slug == slug).first()
    if existing:
        return {"tenant_id": str(existing.id), "created": False}

    tenant = Tenant(name="Pharmacie Démo 2", slug=slug)
    db.add(tenant)
    db.flush()

    db.add(User(
        tenant_id=tenant.id, email="admin.demo2@example.com",
        password_hash=hash_password("demo12345"),
        full_name="Admin Démo 2", roles=["admin"],
    ))
    db.flush()

    db.add_all([
        Medication(tenant_id=tenant.id, code="D2-001", name="Amlodipine 10mg",
                   dci="amlodipine", is_active=True, default_tax_rate=5),
        Medication(tenant_id=tenant.id, code="D2-002", name="Valsartan 80mg",
                   dci="valsartan", is_active=True, default_tax_rate=5),
        Product(tenant_id=tenant.id, sku="D2-P1", name="Compresses stériles",
                category="Premiers soins", is_active=True, default_tax_rate=10),
        Patient(tenant_id=tenant.id, first_name="Paul", last_name="Test2",
                dob=date(1990, 1, 1), consent_flags={}),
    ])
    db.commit()
    return {"tenant_id": str(tenant.id), "slug": slug,
            "admin_email": "admin.demo2@example.com", "created": True}


from datetime import date, timedelta

from app.models.batch import Batch
from app.models.stock import StockItem
from app.models.warehouse import Warehouse, WarehouseLocation, WarehouseZone
from app.services import stock_service


def seed_stock_demo(db: Session, tenant_slug: str = "demo") -> dict:
    """Crée 1 entrepôt + 2 zones + 3 emplacements + lots + stock pour le tenant démo."""
    tenant = db.query(Tenant).filter(Tenant.slug == tenant_slug).first()
    if not tenant:
        return {"created": False, "message": "Tenant demo inexistant"}

    if db.query(Warehouse).filter(Warehouse.tenant_id == tenant.id, Warehouse.code == "MAIN").first():
        return {"created": False, "message": "Entrepôt déjà présent"}

    wh = Warehouse(tenant_id=tenant.id, code="MAIN", name="Entrepôt principal", type="main")
    db.add(wh); db.flush()

    z_amb = WarehouseZone(tenant_id=tenant.id, warehouse_id=wh.id, code="AMB", name="Ambiant", kind="ambiant")
    z_frigo = WarehouseZone(tenant_id=tenant.id, warehouse_id=wh.id, code="FRG", name="Frigo", kind="frigo")
    db.add_all([z_amb, z_frigo]); db.flush()

    # Emplacements avec code-barres scannable
    locs = []
    for z, code, name, bc in [
        (z_amb, "A1", "Rayon A-1", "LOC-A1-0001"),
        (z_amb, "A2", "Rayon A-2", "LOC-A2-0001"),
        (z_frigo, "F1", "Frigo 1", "LOC-F1-0001"),
    ]:
        loc = WarehouseLocation(tenant_id=tenant.id, zone_id=z.id, code=code, name=name, barcode=bc)
        db.add(loc); locs.append(loc)
    db.flush()

    # Barcodes sur les médicaments et produits du seed (idempotent : set si None)
    meds = db.query(Medication).filter(Medication.tenant_id == tenant.id).limit(3).all()
    prods = db.query(Product).filter(Product.tenant_id == tenant.id).limit(2).all()
    for i, m in enumerate(meds):
        if not m.barcode:
            m.barcode = f"MED-{100000 + i}"
    for i, p in enumerate(prods):
        if not p.barcode:
            p.barcode = f"PRD-{200000 + i}"

    # Fournisseurs du seed : posés sur les lots (traçabilité) ; le 3e lot reste « saisi à la main »
    sups = db.query(Supplier).filter(Supplier.tenant_id == tenant.id).order_by(Supplier.name).all()

    def _sup(i: int):
        return sups[i % len(sups)].id if sups and i != 2 else None

    # Stock initial + reorder_level (pour générer des ruptures réalistes)
    for i, m in enumerate(meds):
        batch = Batch(
            tenant_id=tenant.id, item_type="medication", item_id=m.id,
            lot_number=f"LOT-{2024}-{i+1:03d}",
            expiry_date=date.today() + timedelta(days=180 + 30 * i),
            unit_cost=5.0 + i, status="active", supplier_id=_sup(i),
        )
        db.add(batch); db.flush()
        qty = 100
        stock_service.apply_movement(
            db, tenant.id,
            warehouse_id=wh.id, location_id=locs[0].id,
            item_type="medication", item_id=m.id, batch_id=batch.id,
            movement_type="in", quantity=qty, reason="Seed initial",
        )
        # reorder_level : le premier médicament sous le seuil pour générer un stockout
        reorder = 150 if i == 0 else 20
        stock_item = db.query(StockItem).filter(
            StockItem.batch_id == batch.id,
            StockItem.warehouse_id == wh.id,
        ).first()
        if stock_item:
            stock_item.reorder_level = reorder

    for i, p in enumerate(prods):
        batch = Batch(
            tenant_id=tenant.id, item_type="product", item_id=p.id,
            lot_number=f"LOT-P-{i+1:03d}",
            expiry_date=date.today() + timedelta(days=365),
            unit_cost=2.5, status="active", supplier_id=_sup(i),
        )
        db.add(batch); db.flush()
        stock_service.apply_movement(
            db, tenant.id,
            warehouse_id=wh.id, location_id=locs[1].id,
            item_type="product", item_id=p.id, batch_id=batch.id,
            movement_type="in", quantity=50, reason="Seed initial",
        )

    db.commit()
    return {"created": True, "warehouse_id": str(wh.id), "locations": len(locs),
            "batches": len(meds) + len(prods)}
