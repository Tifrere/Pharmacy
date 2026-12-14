import io
import uuid


def _register(client):
    slug = f"pharma-{uuid.uuid4().hex[:8]}"
    payload = {
        "tenant_name": f"Pharmacie {slug}",
        "tenant_slug": slug,
        "admin_email": f"admin-{slug}@example.com",
        "admin_password": "SuperSecret123!",
        "admin_full_name": "Admin Test",
    }
    r = client.post("/api/v1/auth/register-tenant", json=payload)
    assert r.status_code == 201, r.text
    return payload, r.json()


def _auth(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_medication_crud(client):
    _, tokens = _register(client)
    h = _auth(tokens)

    r = client.post(
        "/api/v1/medications",
        headers=h,
        json={
            "code": "MED-001",
            "name": "Paracétamol 500mg",
            "dci": "paracetamol",
            "form": "comprimé",
            "strength": "500mg",
            "atc_code": "N02BE01",
            "requires_prescription": False,
        },
    )
    assert r.status_code == 201, r.text
    med_id = r.json()["id"]

    r = client.get("/api/v1/medications?q=parac", headers=h)
    assert r.status_code == 200
    assert r.json()["total"] == 1

    r = client.patch(f"/api/v1/medications/{med_id}", headers=h, json={"name": "Paracétamol 1g"})
    assert r.status_code == 200
    assert r.json()["name"] == "Paracétamol 1g"

    r = client.delete(f"/api/v1/medications/{med_id}", headers=h)
    assert r.status_code == 204

    r = client.get(f"/api/v1/medications/{med_id}", headers=h)
    assert r.status_code == 404


def test_medication_duplicate_code(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    body = {"code": "DUP-1", "name": "X"}
    assert client.post("/api/v1/medications", headers=h, json=body).status_code == 201
    r = client.post("/api/v1/medications", headers=h, json=body)
    assert r.status_code == 409


def test_medication_import_csv(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    csv_content = (
        "code,name,dci,is_controlled,default_tax_rate\n"
        "M1,Ibuprofène 400,ibuprofen,false,5\n"
        "M2,Morphine 10mg,morphine,true,5\n"
        ",Sans code,,false,0\n"
    ).encode()
    files = {"file": ("meds.csv", io.BytesIO(csv_content), "text/csv")}
    r = client.post("/api/v1/imports/medications", headers=h, files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 2
    assert body["skipped"] == 1
    assert body["errors"]


def test_product_crud(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    r = client.post("/api/v1/products", headers=h, json={"sku": "P-1", "name": "Gel douche"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get(f"/api/v1/products/{pid}", headers=h).status_code == 200
    assert client.delete(f"/api/v1/products/{pid}", headers=h).status_code == 204


def test_patient_customer_supplier_crud(client):
    _, tokens = _register(client)
    h = _auth(tokens)

    r = client.post("/api/v1/patients", headers=h, json={"first_name": "Jean", "last_name": "Dupont"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get(f"/api/v1/patients/{pid}", headers=h).json()["last_name"] == "Dupont"

    r = client.post("/api/v1/customers", headers=h, json={"name": "Clinique X", "type": "company"})
    assert r.status_code == 201

    r = client.post("/api/v1/suppliers", headers=h, json={"name": "Grossiste A"})
    assert r.status_code == 201
    sid = r.json()["id"]
    r = client.patch(f"/api/v1/suppliers/{sid}", headers=h, json={"lead_time_days": 3})
    assert r.status_code == 200
    assert r.json()["lead_time_days"] == 3
