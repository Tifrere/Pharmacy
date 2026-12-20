"""Intelligence multisite : comparaison des sites et transferts recommandés entre sites du réseau.

Deux sortes de recommandations, calculées sur l'optimisation des stocks (optimization.py) :

1. Équilibrage : un site en rupture ou sous son min reçoit d'un site qui a du surplus (dépôt d'abord, puis
   site en surstock au-delà de son max, puis stock dormant), avant de passer une commande fournisseur.
2. Péremption : un lot qui ne sera pas écoulé avant sa date dans son site part vers le site qui vend le plus
   cet article, si celui-ci peut l'écouler à temps.

Les lots sont choisis en FEFO et doivent avoir au moins 30 jours de validité. Rien ne bouge sans l'équipe :
on crée des transferts en brouillon que le site source expédie et que le site destinataire réceptionne.
Les médicaments réglementés sont signalés (registre à tenir des deux côtés).
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.stock import StockItem
from app.services import pricing_service as ps
from app.services.ai import optimization as opt
from app.services.dashboard_service import _daily_series

MIN_VALIDITY_DAYS = 30


def _lots(db: Session, today: date) -> dict:
    """{(wh, t, i): [[batch_id, lot, expiry, qty, cost], …]} triés FEFO, lots valides au moins 30 jours."""
    out: dict = defaultdict(list)
    for w, b, q in db.execute(
        select(StockItem.warehouse_id, Batch, func.sum(StockItem.quantity - StockItem.reserved_quantity))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(Batch.status != "recalled", Batch.deleted_at.is_(None),
               Batch.expiry_date >= today + timedelta(days=MIN_VALIDITY_DAYS))
        .group_by(StockItem.warehouse_id, Batch.id)
        .having(func.sum(StockItem.quantity - StockItem.reserved_quantity) > 0)
        .order_by(Batch.expiry_date)):
        out[(w, b.item_type, b.item_id)].append(
            [b.id, b.lot_number, b.expiry_date, float(q), float(b.unit_cost) if b.unit_cost is not None else None])
    return out


def _take(lots: list, qty: float) -> list[tuple]:
    taken = []
    for lot in lots:
        if qty <= 0:
            break
        q = min(lot[3], qty)
        if q <= 0:
            continue
        lot[3] -= q
        qty -= q
        taken.append((lot[0], lot[1], lot[2], q, lot[4]))
    return taken


def recommendations(db: Session, data: dict | None = None, today: date | None = None) -> list[dict]:
    import uuid as _uuid
    today = today or ps.local_today()
    data = data or opt.compute(db, today)
    rows = data["rows"]
    lots = _lots(db, today)
    by_item: dict = defaultdict(list)
    for r in rows:
        by_item[(r["item_type"], r["item_id"])].append(r)
    recos = []

    for key, rs in by_item.items():
        if len(rs) < 2:
            continue
        # 1. Équilibrage
        receivers = sorted([r for r in rs if r["status"] in ("rupture", "sous_min") and r["site_type"] != "Dépôt"],
                           key=lambda r: (r["cover_days"] or 0))
        donors = []
        for r in rs:
            if r["site_type"] == "Dépôt":
                avail, why = r["stock"], "dépôt"
            elif r["status"] == "surstock":
                avail, why = r["stock"] - r["max"], "surstock"
            elif r["status"] == "dormant":
                avail, why = r["stock"], "stock dormant"
            else:
                continue
            if avail >= 1:
                donors.append([r, math.floor(avail), why])
        donors.sort(key=lambda d: ({"dépôt": 0, "surstock": 1, "stock dormant": 2}[d[2]], -d[1]))
        for rc in receivers:
            need = math.ceil(rc["max"] - rc["stock"] - rc["incoming"])
            for d in donors:
                if need <= 0:
                    break
                dr, avail, why = d
                if avail <= 0 or dr["warehouse_id"] == rc["warehouse_id"]:
                    continue
                lot_list = lots.get((_uuid.UUID(dr["warehouse_id"]), key[0], _uuid.UUID(key[1])), [])
                taken = _take(lot_list, min(need, avail))
                if not taken:
                    continue
                q = sum(t[3] for t in taken)
                d[1] -= q
                need -= q
                for bid, lot, exp, tq, cost in taken:
                    recos.append({
                        "kind": "equilibrage", "item_type": key[0], "item_id": key[1], "name": rc["name"],
                        "regulated": rc["regulated"], "from_warehouse_id": dr["warehouse_id"],
                        "from": dr["warehouse"], "to_warehouse_id": rc["warehouse_id"], "to": rc["warehouse"],
                        "batch_id": str(bid), "lot_number": lot, "expiry_date": exp.isoformat(), "quantity": tq,
                        "value": round(tq * (cost or rc["unit_cost"] or 0), 2),
                        "reason": (f"{rc['warehouse']} : {'rupture' if rc['status'] == 'rupture' else 'sous le min'}"
                                   f" (stock {rc['stock']:g}, min {rc['min']:g}, {rc['daily_demand']:g}/jour) ; "
                                   f"{dr['warehouse']} : {why} (stock {dr['stock']:g})."),
                        "priority": 0 if rc["status"] == "rupture" else 1,
                    })

        # 2. Péremption : lots qui ne s'écouleront pas dans leur site
        best = max(rs, key=lambda r: r["daily_demand"])
        if best["daily_demand"] <= 0:
            continue
        for r in rs:
            if r["warehouse_id"] == best["warehouse_id"] or r["site_type"] == "Dépôt":
                continue
            lot_list = lots.get((_uuid.UUID(r["warehouse_id"]), key[0], _uuid.UUID(key[1])), [])
            used = 0.0
            dest_used = best["stock"]
            for lot in lot_list:
                if lot[3] < 1:
                    continue
                days_left = (lot[2] - today).days
                sell_here = max(0.0, r["daily_demand"] * days_left - used)
                used += min(lot[3], sell_here)
                at_risk = math.floor(lot[3] - min(lot[3], sell_here))
                if at_risk < 1 or days_left > 180:
                    continue
                capacity = math.floor(best["daily_demand"] * days_left - dest_used)
                q = min(at_risk, capacity)
                if q < 1:
                    continue
                dest_used += q
                lot[3] -= q
                cost = lot[4] or r["unit_cost"] or 0
                recos.append({
                    "kind": "peremption", "item_type": key[0], "item_id": key[1], "name": r["name"],
                    "regulated": r["regulated"], "from_warehouse_id": r["warehouse_id"], "from": r["warehouse"],
                    "to_warehouse_id": best["warehouse_id"], "to": best["warehouse"], "batch_id": str(lot[0]),
                    "lot_number": lot[1], "expiry_date": lot[2].isoformat(), "quantity": q,
                    "value": round(q * cost, 2),
                    "reason": (f"Lot {lot[1]} périmé le {lot[2].strftime('%d/%m/%Y')} : {r['warehouse']} n'en écoule "
                               f"que {r['daily_demand']:g}/jour, {best['warehouse']} {best['daily_demand']:g}/jour."),
                    "priority": 2,
                })
    recos.sort(key=lambda x: (x["priority"], -x["value"]))
    return recos


def site_comparison(db: Session, data: dict, days: int = 30, today: date | None = None) -> list[dict]:
    today = today or ps.local_today()
    first, last = today - timedelta(days=days), today - timedelta(days=1)
    tid = db.info.get("tenant_id")
    out = []
    for s in data["sites"]:
        import uuid as _uuid
        wid = _uuid.UUID(s["id"])
        series = _daily_series(db, tid, wid, first, last)
        revenue = sum(d["revenue"] for d in series)
        net = sum(d["net_revenue"] for d in series)
        cost = sum(d["cost"] for d in series)
        rows = [r for r in data["rows"] if r["warehouse_id"] == s["id"]]
        demand_rows = [r for r in rows if r["daily_demand"] > 0]
        sv = sum(r["stock_value"] for r in rows)
        out.append({
            **s, "revenue": round(revenue, 2), "margin": round(net - cost, 2),
            "margin_pct": round((net - cost) / net * 100, 1) if net else None,
            "stock_value": round(sv, 2), "cover_days": round(sv / (cost / days), 0) if cost else None,
            "items": len(rows), "rupture": sum(r["status"] == "rupture" for r in rows),
            "sous_min": sum(r["status"] == "sous_min" for r in rows),
            "excess_value": round(sum(r["excess_value"] for r in rows if r["status"] == "surstock"), 2),
            "dormant_value": round(sum(r["excess_value"] for r in rows if r["status"] == "dormant"), 2),
            "availability_pct": round((1 - sum(r["status"] == "rupture" for r in demand_rows) / len(demand_rows))
                                      * 100, 1) if demand_rows else None,
        })
    return out
