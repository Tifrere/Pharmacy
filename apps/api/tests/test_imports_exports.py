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


def test_import_products_csv(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    csv_content = (
        "sku,name,category,is_active\n"
        "P1,Gel douche,Hygiène,true\n"
        "P2,Thermomètre,Dispositifs,true\n"
        ",Sans SKU,Hygiène,true\n"
    ).encode()
    files = {"file": ("products.csv", io.BytesIO(csv_content), "text/csv")}
    r = client.post("/api/v1/imports/products", headers=h, files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == 2
    assert body["skipped"] == 1

    r = client.get("/api/v1/products", headers=h)
    assert r.json()["total"] == 2


def test_import_patients_csv(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    csv_content = (
        b"first_name,last_name,phone,email\n"
        b"Jean,Dupont,+50912345678,jean@example.com\n"
        b"Marie,Curie,+50912345679,\n"
    )
    files = {"file": ("patients.csv", io.BytesIO(csv_content), "text/csv")}
    r = client.post("/api/v1/imports/patients", headers=h, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2

    r = client.get("/api/v1/patients", headers=h)
    assert r.json()["total"] == 2


def test_import_suppliers_csv(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    csv_content = (
        b"name,payment_terms_days,lead_time_days,is_active\n"
        b"Grossiste A,30,3,true\n"
        b"Grossiste B,45,5,true\n"
    )
    files = {"file": ("suppliers.csv", io.BytesIO(csv_content), "text/csv")}
    r = client.post("/api/v1/imports/suppliers", headers=h, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2

    r = client.get("/api/v1/suppliers", headers=h)
    items = r.json()["items"]
    assert any(s["name"] == "Grossiste A" and s["payment_terms_days"] == 30 for s in items)


def test_import_medications_xlsx(client):
    from openpyxl import Workbook

    _, tokens = _register(client)
    h = _auth(tokens)

    wb = Workbook()
    ws = wb.active
    ws.append(["code", "name", "dci", "is_controlled"])
    ws.append(["M1", "Paracétamol", "paracetamol", False])
    ws.append(["M2", "Morphine", "morphine", True])
    buf = io.BytesIO()
    wb.save(buf)

    files = {
        "file": (
            "meds.xlsx",
            io.BytesIO(buf.getvalue()),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    }
    r = client.post("/api/v1/imports/medications", headers=h, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2


def test_export_medications_csv(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    client.post("/api/v1/medications", headers=h, json={"code": "M1", "name": "Paracétamol"})

    r = client.get("/api/v1/exports/medications?fmt=csv", headers=h)
    assert r.status_code == 200, r.text
    assert "text/csv" in r.headers["content-type"]
    assert "Paracétamol" in r.text
    assert "Content-Disposition" in r.headers


def test_export_products_xlsx(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    client.post("/api/v1/products", headers=h, json={"sku": "P1", "name": "Gel"})

    r = client.get("/api/v1/exports/products?fmt=xlsx", headers=h)
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers["content-type"]
    assert len(r.content) > 0


def test_import_template(client):
    r = client.get("/api/v1/imports/templates/medications")
    assert r.status_code == 200
    assert "code" in r.json()["headers"]
    assert "name" in r.json()["headers"]


def test_export_unknown_entity(client):
    _, tokens = _register(client)
    h = _auth(tokens)
    r = client.get("/api/v1/exports/unknown", headers=h)
    assert r.status_code == 404
