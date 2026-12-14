

def test_summary_pdf(client, registered):
    _, _, h = registered
    r = client.get("/api/v1/reports/summary.pdf", headers=h, params={"horizon_days": 30})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content.startswith(b"%PDF-")
    assert "summary-30d.pdf" in r.headers["content-disposition"]


def test_stockouts_csv(client, registered):
    _, _, h = registered
    r = client.get("/api/v1/reports/stockouts.csv", headers=h)
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    # Header CSV présent
    assert "code,name,warehouse_name,quantity,reorder_level,shortfall,suggested_order_qty" in r.text


def test_expiring_csv(client, registered):
    _, _, h = registered
    r = client.get("/api/v1/reports/expiring.csv", headers=h, params={"horizon_days": 90})
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "lot_number,code,name,expiry_date,days_to_expiry,quantity_remaining,value_at_cost,bucket" in r.text
