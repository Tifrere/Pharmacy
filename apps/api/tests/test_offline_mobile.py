"""Caisse hors ligne (catalogue, synchronisation idempotente) et paiements MonCash / NatCash."""
import uuid
from datetime import UTC, datetime, timedelta

import httpx

from tests.conftest import *  # noqa
from tests.test_sales_dispensing import _setup, _stock


def _product(client, h, wh, *, qty=5, price=100):
    """Produit vendable en caisse (pas d'ordonnance), avec stock et prix."""
    p = client.post("/api/v1/products", headers=h, json={"sku": "GEL", "name": "Gel hydroalcoolique"}).json()
    b = client.post("/api/v1/batches", headers=h, json={
        "item_type": "product", "item_id": p["id"], "lot_number": "G1",
        "expiry_date": (datetime.now(UTC).date() + timedelta(days=200)).isoformat(), "unit_cost": 40}).json()
    loc_id = client.get("/api/v1/stock", headers=h, params={"warehouse_id": wh["id"]}).json()["items"][0]["location_id"]
    r = client.post("/api/v1/stock/movements", headers=h, json={
        "warehouse_id": wh["id"], "location_id": loc_id, "item_type": "product", "item_id": p["id"],
        "batch_id": b["id"], "movement_type": "in", "quantity": qty})
    assert r.status_code in (200, 201), r.text
    pl = client.get("/api/v1/pricing/price-lists", headers=h).json()
    pl_id = (pl["items"] if isinstance(pl, dict) else pl)[0]["id"]
    r = client.post(f"/api/v1/pricing/price-lists/{pl_id}/items", headers=h,
                    json={"item_type": "product", "item_id": p["id"], "price": price})
    assert r.status_code == 201, r.text
    return p


def _offline_sale(wh, item, qty, price, *, sync_id=None, number="HL-OFF-0001", payments=None, item_type="product"):
    return {"sync_id": str(sync_id or uuid.uuid4()), "sale_number": number,
            "sold_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(), "warehouse_id": wh["id"],
            "lines": [{"item_type": item_type, "item_id": item["id"], "quantity": qty, "unit_price": price,
                       "tax_rate": 0, "discount": 0}],
            "payments": payments or [{"method": "cash", "amount": qty * price}]}


def test_offline_pack_and_idempotent_sync(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)                    # médicament sur ordonnance
    gel = _product(client, h, wh, qty=5, price=100)

    pack = client.get(f"/api/v1/pos/offline-pack?warehouse_id={wh['id']}", headers=h).json()
    items = {i["item_id"]: i for i in pack["items"]}
    assert items[gel["id"]]["unit_price"] == 100 and items[gel["id"]]["available"] == 5
    assert items[med["id"]]["requires_prescription"] is True
    assert pack["warehouse"]["name"] == "Officine" and pack["pharmacy_name"]

    # Vente hors ligne au prix affiché (90 HTG, le prix serveur est 100) : conservé, écart signalé
    sale = _offline_sale(wh, gel, 2, 90)
    r = client.post("/api/v1/pos/sync", headers=h, json={"sales": [sale]}).json()
    assert r["created"] == 1
    [res] = r["results"]
    assert res["sale_number"] == "HL-OFF-0001" and any("Prix hors ligne" in w for w in res["warnings"])
    s = client.get(f"/api/v1/pos/sales/{res['sale_id']}", headers=h).json()
    assert s["offline_created"] and s["total"] == 180 and s["synced_at"]
    assert s["sold_at"][:13] == sale["sold_at"][:13]

    # Renvoi (connexion coupée pendant la réponse) : pas de doublon, stock sorti une seule fois
    r = client.post("/api/v1/pos/sync", headers=h, json={"sales": [sale]}).json()
    assert r["duplicates"] == 1 and r["created"] == 0
    pack = client.get(f"/api/v1/pos/offline-pack?warehouse_id={wh['id']}", headers=h).json()
    assert {i["item_id"]: i for i in pack["items"]}[gel["id"]]["available"] == 3


def test_sync_shortfall_rejects_rx_and_keeps_others(client, registered):
    _, _, h = registered
    med, wh, _, _ = _setup(client, h)
    gel = _product(client, h, wh, qty=2, price=100)
    rx = _offline_sale(wh, med, 1, 250, item_type="medication", number="HL-OFF-0002")
    short = _offline_sale(wh, gel, 3, 100, number="HL-OFF-0003")       # 3 vendus, 2 en stock
    r = client.post("/api/v1/pos/sync", headers=h, json={"sales": [rx, short]}).json()
    by = {x["sync_id"]: x for x in r["results"]}
    assert by[rx["sync_id"]]["status"] == "rejected" and "ordonnance" in by[rx["sync_id"]]["error"]
    ok = by[short["sync_id"]]
    assert ok["status"] == "created" and any("Stock insuffisant" in w for w in ok["warnings"])
    s = client.get(f"/api/v1/pos/sales/{ok['sale_id']}", headers=h).json()
    assert s["total"] == 300 and sum(ln["quantity"] for ln in s["lines"]) == 3
    pack = client.get(f"/api/v1/pos/offline-pack?warehouse_id={wh['id']}", headers=h).json()
    assert {i["item_id"]: i for i in pack["items"]}[gel["id"]]["available"] == 0    # jamais négatif
    assert _stock(client, h, wh, med)["total_quantity"] == 13.0                       # rien sorti


def test_mobile_money_demo_flow(client, registered):
    _, _, h = registered
    _, wh, _, _ = _setup(client, h)
    gel = _product(client, h, wh, qty=5, price=100)
    provs = {p["provider"]: p["mode"] for p in client.get("/api/v1/payments/mobile/providers", headers=h).json()}
    assert provs == {"moncash": "demo", "natcash": "demo"}

    mp = client.post("/api/v1/payments/mobile", headers=h, json={"provider": "moncash", "amount": 200}).json()
    assert mp["status"] == "pending" and "<svg" in mp["qr_svg"]
    sale = {"warehouse_id": wh["id"], "lines": [{"item_type": "product", "item_id": gel["id"], "quantity": 2}],
            "payments": [{"method": "mobile", "amount": 200, "provider": "moncash", "mobile_payment_id": mp["id"]}]}
    r = client.post("/api/v1/pos/sales", headers=h, json=sale)
    assert r.status_code == 400 and "non confirmé" in r.json()["detail"]
    assert _stock_of(client, h, wh, gel) == 5                        # rien n'est sorti

    paid = client.post(f"/api/v1/payments/mobile/{mp['id']}/simulate", headers=h, json={"outcome": "paid"}).json()
    assert paid["status"] == "paid" and paid["transaction_id"].startswith("DEMO-")
    r = client.post("/api/v1/pos/sales", headers=h, json=sale)
    assert r.status_code == 201, r.text
    assert r.json()["payments"][0]["provider"] == "moncash"
    assert client.get(f"/api/v1/payments/mobile/{mp['id']}", headers=h).json()["sale_id"] == r.json()["id"]
    # Un paiement ne sert qu'une fois
    r2 = client.post("/api/v1/pos/sales", headers=h, json=sale)
    assert r2.status_code == 400 and "déjà servi" in r2.json()["detail"]

    # Montant différent du ticket
    mp2 = client.post("/api/v1/payments/mobile", headers=h, json={"provider": "natcash", "amount": 50}).json()
    client.post(f"/api/v1/payments/mobile/{mp2['id']}/simulate", headers=h, json={"outcome": "paid"})
    sale["payments"][0] |= {"provider": "natcash", "mobile_payment_id": mp2["id"], "amount": 100}
    sale["lines"][0]["quantity"] = 1
    r3 = client.post("/api/v1/pos/sales", headers=h, json=sale)
    assert r3.status_code == 400 and "montant" in r3.json()["detail"].lower()
    # Annulation
    mp3 = client.post("/api/v1/payments/mobile", headers=h, json={"provider": "natcash", "amount": 10}).json()
    assert client.post(f"/api/v1/payments/mobile/{mp3['id']}/cancel", headers=h).json()["status"] == "cancelled"


def _stock_of(client, h, wh, item):
    pack = client.get(f"/api/v1/pos/offline-pack?warehouse_id={wh['id']}", headers=h).json()
    return {i["item_id"]: i for i in pack["items"]}[item["id"]]["available"]


def test_moncash_live_calls_are_wired(client, registered, monkeypatch):
    """Avec des identifiants, la caisse appelle l'API MonCash (simulée ici) : jeton, création, vérification."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "MONCASH_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "MONCASH_CLIENT_SECRET", "secret")
    calls = []

    def fake_post(url, **kw):
        calls.append(url)
        req = httpx.Request("POST", url)
        if url.endswith("/oauth/token"):
            assert kw["auth"] == ("cid", "secret")
            return httpx.Response(200, json={"access_token": "tok"}, request=req)
        if url.endswith("/v1/CreatePayment"):
            assert kw["headers"]["Authorization"] == "Bearer tok"
            return httpx.Response(202, json={"payment_token": {"token": "abc"}, "status": 202, "mode": "sandbox"},
                                  request=req)
        if url.endswith("/v1/RetrieveOrderPayment"):
            return httpx.Response(200, json={"payment": {"message": "successful", "transaction_id": "2154",
                                                         "cost": 150, "payer": "50937007700", "reference": "x"}},
                                  request=req)
        raise AssertionError(url)

    monkeypatch.setattr("app.services.mobile_money.httpx.post", fake_post)
    _, _, h = registered
    mp = client.post("/api/v1/payments/mobile", headers=h, json={"provider": "moncash", "amount": 150}).json()
    assert mp["mode"] == "sandbox"
    assert mp["payment_url"] == ("https://sandbox.moncashbutton.digicelgroup.com/Moncash-middleware/"
                                 "Payment/Redirect?token=abc")
    got = client.get(f"/api/v1/payments/mobile/{mp['id']}", headers=h).json()
    assert got["status"] == "paid" and got["transaction_id"] == "2154" and got["payer"] == "•••• 7700"
    assert client.post(f"/api/v1/payments/mobile/{mp['id']}/simulate", headers=h, json={}).status_code == 400


def test_natcash_callback_signature(monkeypatch):
    from app.core.config import settings
    from app.services import mobile_money as mm
    for k, v in (("NATCASH_PARTNER_CODE", "P"), ("NATCASH_PRIVATE_KEY", "K"), ("NATCASH_FUNCTION_CODE", "F"),
                 ("NATCASH_USERNAME", "u"), ("NATCASH_PASSWORD", "p")):
        monkeypatch.setattr(settings, k, v)
    sig = mm._nc_hmac(mm._nc_hash("F", "NX1") + "NX1" + "0", "F")
    assert mm.natcash_callback_valid("NX1", 0, sig)
    assert not mm.natcash_callback_valid("NX1", 0, "bad")
    assert mm._nc_amount(10.0) == "10" and mm._nc_amount(10.5) == "10.5"


def test_online_sale_retry_then_sync_is_not_duplicated(client, registered):
    """Réponse perdue pendant l'encaissement en ligne : la caisse renvoie la vente (même sync_id),
    puis la met dans sa file hors ligne. Le serveur ne l'enregistre qu'une fois."""
    _, _, h = registered
    _, wh, _, _ = _setup(client, h)
    gel = _product(client, h, wh, qty=5, price=100)
    sid = str(uuid.uuid4())
    body = {"warehouse_id": wh["id"], "sync_id": sid,
            "lines": [{"item_type": "product", "item_id": gel["id"], "quantity": 1}],
            "payments": [{"method": "cash", "amount": 100}]}
    a = client.post("/api/v1/pos/sales", headers=h, json=body)
    b = client.post("/api/v1/pos/sales", headers=h, json=body)
    assert a.status_code == 201 and b.json()["id"] == a.json()["id"]
    r = client.post("/api/v1/pos/sync", headers=h,
                    json={"sales": [_offline_sale(wh, gel, 1, 100, sync_id=sid, number="HL-OFF-0009")]}).json()
    assert r["duplicates"] == 1 and r["results"][0]["sale_number"] == a.json()["sale_number"]
    pack = client.get(f"/api/v1/pos/offline-pack?warehouse_id={wh['id']}", headers=h).json()
    assert {i["item_id"]: i for i in pack["items"]}[gel["id"]]["available"] == 4
