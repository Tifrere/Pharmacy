"""Rapports du module Dépenses et charges d'exploitation (R24 à R38).

Une charge est comptée à la date de la dépense dès qu'elle est validée (payée ou non) ; les
décaissements (paiements) sont rapportés à leur date de paiement. Montants en HTG.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.expense import ExpenseCategory, ExpensePayment, ExpenseRecurrence, Payee
from app.models.finance import Expense
from app.models.warehouse import Warehouse
from app.services import expense_service as xs
from app.services.expense_service import _n
from app.services.reports.builders import _d, _period
from app.services.reports.engine import Column, Kpi, ReportResult, Section

NOTE = ("Charges constatées à la date de la dépense dès leur validation, payées ou non. Brouillons, dépenses en "
        "attente de validation et dépenses annulées exclus. Montants convertis en HTG au taux de la saisie.")


def _f(v) -> float:
    return float(v or 0)


def _labels(db: Session) -> dict:
    return {"cats": xs.category_names(db),
            "subs": dict(db.execute(select(ExpenseCategory.id, ExpenseCategory.name)
                                    .where(ExpenseCategory.parent_id.is_not(None))).all()),
            "payees": dict(db.execute(select(Payee.id, Payee.name)).all()),
            "sites": dict(db.execute(select(Warehouse.id, Warehouse.name)).all())}


def _rows(db: Session, first: date, last: date, wh=None, extra=()) -> list[Expense]:
    f = xs.counted(Expense.expense_date >= first, Expense.expense_date <= last, *extra)
    if wh:
        f.append(Expense.warehouse_id == wh)
    return db.scalars(select(Expense).where(*f).order_by(Expense.expense_date, Expense.number)).all()


def _line(e: Expense, L: dict) -> dict:
    return {"date": e.expense_date.isoformat(), "number": e.number, "category": L["cats"].get(e.category, e.category),
            "subcategory": L["subs"].get(e.subcategory_id) or "", "description": e.description,
            "payee": L["payees"].get(e.payee_id) or "", "site": L["sites"].get(e.warehouse_id) or "Commun",
            "nature": "Fixe" if e.nature == "fixed" else "Variable",
            "original": f"{_n(_f(e.amount_currency or e.amount), 2)} {e.currency}"
            if e.currency != "HTG" else "",
            "amount": _f(e.amount), "paid": _f(e.paid_amount), "remaining": round(_f(e.amount) - _f(e.paid_amount), 2),
            "status": xs.STATUS_LABELS.get(e.status, e.status),
            "due": e.due_date.isoformat() if e.due_date else None}


LINE_COLS = [Column("date", "Date", "date"), Column("number", "N°"), Column("category", "Catégorie"),
             Column("subcategory", "Sous-catégorie"), Column("description", "Libellé"),
             Column("payee", "Bénéficiaire"), Column("site", "Site"), Column("amount", "Montant", "money"),
             Column("paid", "Payé", "money"), Column("status", "Statut")]


def _group(items: list[Expense], key) -> list[dict]:
    g: dict = defaultdict(lambda: {"amount": 0.0, "paid": 0.0, "count": 0})
    for e in items:
        k = key(e)
        g[k]["amount"] += _f(e.amount)
        g[k]["paid"] += _f(e.paid_amount)
        g[k]["count"] += 1
    total = sum(v["amount"] for v in g.values()) or 1
    return sorted(({"label": k, "count": v["count"], "amount": round(v["amount"], 2), "paid": round(v["paid"], 2),
                    "unpaid": round(v["amount"] - v["paid"], 2), "share": round(v["amount"] / total * 100, 1)}
                   for k, v in g.items()), key=lambda r: -r["amount"])


GROUP_COLS = lambda label: [Column("label", label), Column("count", "Nombre", "int"),  # noqa: E731
                            Column("amount", "Montant", "money"), Column("paid", "Payé", "money"),
                            Column("unpaid", "Reste à payer", "money"), Column("share", "Part", "pct")]


def _kpis(items: list[Expense]) -> list[Kpi]:
    tot = sum(_f(e.amount) for e in items)
    paid = sum(_f(e.paid_amount) for e in items)
    fixed = sum(_f(e.amount) for e in items if e.nature == "fixed")
    return [Kpi("Dépenses", tot), Kpi("Payées", paid), Kpi("Impayées", tot - paid, tone="warn" if tot - paid else None),
            Kpi("Fixes", fixed), Kpi("Variables", tot - fixed), Kpi("Nombre", len(items), kind="int")]


def _sub(first: date, last: date, wh, L) -> str:
    s = f"Du {_d(first)} au {_d(last)}"
    return s + (f" · {L['sites'].get(wh, 'site')}" if wh else " · tous les sites")


def journal(title: str):
    """R24 à R27 : journal des dépenses de la période (jour, semaine, mois, année)."""
    def build(db: Session, tenant, p: dict) -> ReportResult:
        first, last = _period(p)
        wh = p.get("warehouse_id")
        L = _labels(db)
        items = _rows(db, first, last, wh)
        sections = [
            Section("Par catégorie", GROUP_COLS("Catégorie"), _group(items, lambda e: L["cats"].get(e.category, e.category))),
            Section("Détail des dépenses", LINE_COLS, [_line(e, L) for e in items], primary=True,
                    totals={"date": "Total", "amount": round(sum(_f(e.amount) for e in items), 2),
                            "paid": round(sum(_f(e.paid_amount) for e in items), 2)}),
        ]
        if (last - first).days >= 27:
            months: dict = defaultdict(float)
            for e in items:
                months[e.expense_date.strftime("%Y-%m")] += _f(e.amount)
            sections.insert(1, Section("Par mois", [Column("month", "Mois"), Column("amount", "Montant", "money")],
                                       [{"month": m, "amount": round(a, 2)} for m, a in sorted(months.items())]))
        return ReportResult(title=title, subtitle=_sub(first, last, wh, L), kpis=_kpis(items), sections=sections,
                            notes=[NOTE], landscape=True)
    return build


def by_category(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    items = _rows(db, first, last, wh)
    subs = _group(items, lambda e: f"{L['cats'].get(e.category, e.category)} · "
                                   f"{L['subs'].get(e.subcategory_id) or 'sans sous-catégorie'}")
    return ReportResult(
        title="Dépenses par catégorie", subtitle=_sub(first, last, wh, L), kpis=_kpis(items),
        sections=[Section("Catégories", GROUP_COLS("Catégorie"),
                          _group(items, lambda e: L["cats"].get(e.category, e.category)), primary=True),
                  Section("Sous-catégories", GROUP_COLS("Catégorie · sous-catégorie"), subs)],
        notes=[NOTE])


def by_payee(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    items = _rows(db, first, last, wh)
    return ReportResult(
        title="Dépenses par bénéficiaire", subtitle=_sub(first, last, wh, L), kpis=_kpis(items),
        sections=[Section("Bénéficiaires", GROUP_COLS("Bénéficiaire"),
                          _group(items, lambda e: L["payees"].get(e.payee_id) or "Non renseigné"), primary=True)],
        notes=[NOTE, "« Non renseigné » : dépenses saisies sans bénéficiaire."])


def by_site(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    L = _labels(db)
    items = _rows(db, first, last)
    cats = sorted({L["cats"].get(e.category, e.category) for e in items})
    cross: dict = defaultdict(lambda: defaultdict(float))
    for e in items:
        cross[L["sites"].get(e.warehouse_id) or "Commun (non affecté)"][L["cats"].get(e.category, e.category)] += _f(e.amount)
    rows = [{"site": s, **{c: round(v.get(c, 0.0), 2) for c in cats}, "total": round(sum(v.values()), 2)}
            for s, v in sorted(cross.items(), key=lambda kv: -sum(kv[1].values()))]
    return ReportResult(
        title="Dépenses par pharmacie ou dépôt", subtitle=f"Du {_d(first)} au {_d(last)}", kpis=_kpis(items),
        sections=[Section("Par site", GROUP_COLS("Site"),
                          _group(items, lambda e: L["sites"].get(e.warehouse_id) or "Commun (non affecté)"), primary=True),
                  Section("Site × catégorie", [Column("site", "Site")] + [Column(c, c, "money") for c in cats]
                          + [Column("total", "Total", "money")], rows)],
        notes=[NOTE, "Les charges communes (non affectées à un site) sont réparties dans le rapport Rentabilité."],
        landscape=True)


def fixed_variable(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    items = _rows(db, first, last, wh)
    rows = _group(items, lambda e: f"{'Fixe' if e.nature == 'fixed' else 'Variable'} · {L['cats'].get(e.category, e.category)}")
    pn = xs.pnl(db, tenant.id, first, last, wh)
    notes = [NOTE, "Charge fixe : due quelle que soit l'activité (loyer, salaires, abonnements). "
                   "Variable : suit l'activité (carburant, transport, fournitures)."]
    if pn["break_even_revenue"]:
        notes.append(f"Seuil de rentabilité sur la période : {_n(pn['break_even_revenue'])} HTG de chiffre d'affaires "
                     f"(charges fixes / taux de marge brute de {_n(pn['gross_margin_pct'], 1)} %).")
    return ReportResult(
        title="Dépenses fixes et variables", subtitle=_sub(first, last, wh, L), kpis=_kpis(items),
        sections=[Section("Nature", GROUP_COLS("Nature"),
                          _group(items, lambda e: "Fixes" if e.nature == "fixed" else "Variables"), primary=True),
                  Section("Nature × catégorie", GROUP_COLS("Nature · catégorie"), rows)],
        notes=notes)


def paid_unpaid(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    items = _rows(db, first, last, wh)
    unpaid = [e for e in items if e.status != "paid"]
    return ReportResult(
        title="Dépenses payées et impayées", subtitle=_sub(first, last, wh, L), kpis=_kpis(items),
        sections=[Section("Par statut", GROUP_COLS("Statut"),
                          _group(items, lambda e: xs.STATUS_LABELS.get(e.status, e.status))),
                  Section("Reste à payer", [Column("due", "Échéance", "date"), *LINE_COLS[1:5], LINE_COLS[5],
                                            Column("amount", "Montant", "money"), Column("paid", "Payé", "money"),
                                            Column("remaining", "Reste", "money")],
                          [_line(e, L) for e in sorted(unpaid, key=lambda e: e.due_date or e.expense_date)],
                          primary=True,
                          totals={"due": "Total", "remaining": round(sum(_f(e.amount) - _f(e.paid_amount)
                                                                         for e in unpaid), 2)})],
        notes=[NOTE])


def schedule(db: Session, tenant, p: dict) -> ReportResult:
    """R33 : échéancier : impayés en retard et à venir, plus les récurrences des prochains jours."""
    from app.services.pricing_service import local_today
    horizon = p.get("horizon_days") or 30
    today = local_today()
    L = _labels(db)
    open_ = xs.overdue(db, today, horizon=horizon)
    rows = []
    for e in open_:
        d = _line(e, L)
        d["days"] = (e.due_date - today).days if e.due_date else None
        d["state"] = "En retard" if e.due_date and e.due_date < today else "À venir"
        rows.append(d)
    rate = xs.rate_for(db, tenant.id, "USD")
    upcoming = []
    for r in db.scalars(select(ExpenseRecurrence).where(ExpenseRecurrence.is_active.is_(True))):
        for d in xs.occurrences(r, today + timedelta(days=1), today + timedelta(days=horizon)):
            upcoming.append({"date": d.isoformat(), "description": r.description,
                             "category": L["cats"].get(r.category, r.category),
                             "payee": L["payees"].get(r.payee_id) or "", "frequency": xs.FREQ_LABELS[r.frequency],
                             "amount": round(_f(r.amount_currency) * (rate if r.currency == "USD" else 1), 2)})
    upcoming.sort(key=lambda u: u["date"])
    late = [r for r in rows if r["state"] == "En retard"]
    return ReportResult(
        title="Échéancier des dépenses", subtitle=f"Au {_d(today)}, horizon {horizon} jours",
        kpis=[Kpi("En retard", sum(r["remaining"] for r in late), tone="bad" if late else None),
              Kpi("À payer sous l'horizon", sum(r["remaining"] for r in rows if r["state"] == "À venir")),
              Kpi("Récurrences à venir", sum(u["amount"] for u in upcoming)),
              Kpi("Dépenses ouvertes", len(rows), kind="int")],
        sections=[Section("Dépenses validées à payer", [Column("due", "Échéance", "date"), Column("state", "État"),
                                                         Column("days", "Jours", "int"), Column("number", "N°"),
                                                         Column("description", "Libellé"), Column("payee", "Bénéficiaire"),
                                                         Column("remaining", "Reste à payer", "money")], rows,
                          primary=True),
                  Section("Récurrences à venir (pas encore créées)",
                          [Column("date", "Date", "date"), Column("description", "Libellé"),
                           Column("category", "Catégorie"), Column("payee", "Bénéficiaire"),
                           Column("frequency", "Fréquence"), Column("amount", "Montant estimé", "money")], upcoming)],
        notes=["Les montants en dollars des récurrences sont estimés au taux du jour."])


def by_method(db: Session, tenant, p: dict) -> ReportResult:
    """R34 : décaissements (paiements) par mode et par source, à la date de paiement."""
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    q = (select(ExpensePayment, Expense).join(Expense, Expense.id == ExpensePayment.expense_id)
         .where(ExpensePayment.paid_on >= first, ExpensePayment.paid_on <= last, Expense.deleted_at.is_(None))
         .order_by(ExpensePayment.paid_on))
    if wh:
        q = q.where(Expense.warehouse_id == wh)
    pays = db.execute(q).all()

    def grp(key):
        g: dict = defaultdict(lambda: [0.0, 0])
        for pmt, _e in pays:
            g[key(pmt)][0] += _f(pmt.amount)
            g[key(pmt)][1] += 1
        tot = sum(v[0] for v in g.values()) or 1
        return [{"label": k, "count": v[1], "amount": round(v[0], 2), "share": round(v[0] / tot * 100, 1)}
                for k, v in sorted(g.items(), key=lambda kv: -kv[1][0])]
    cols = lambda label: [Column("label", label), Column("count", "Paiements", "int"),  # noqa: E731
                          Column("amount", "Montant", "money"), Column("share", "Part", "pct")]
    total = sum(_f(pm.amount) for pm, _e in pays)
    return ReportResult(
        title="Dépenses par mode de paiement", subtitle=_sub(first, last, wh, L),
        kpis=[Kpi("Décaissements", total), Kpi("Paiements", len(pays), kind="int")],
        sections=[Section("Par mode", cols("Mode"), grp(lambda pm: xs.METHOD_LABELS.get(pm.method, pm.method))),
                  Section("Par source de financement", cols("Source"),
                          grp(lambda pm: pm.source_label or xs.SOURCE_LABELS.get(pm.source, pm.source))),
                  Section("Détail des paiements",
                          [Column("date", "Payé le", "date"), Column("number", "Dépense"), Column("description", "Libellé"),
                           Column("method", "Mode"), Column("source", "Source"), Column("reference", "Référence"),
                           Column("amount", "Montant", "money")],
                          [{"date": pm.paid_on.isoformat(), "number": e.number, "description": e.description,
                            "method": xs.METHOD_LABELS.get(pm.method, pm.method),
                            "source": pm.source_label or xs.SOURCE_LABELS.get(pm.source, pm.source),
                            "reference": pm.reference or "", "amount": _f(pm.amount)} for pm, e in pays],
                          primary=True, totals={"date": "Total", "amount": round(total, 2)})],
        notes=["Décaissements à la date du paiement (et non de la dépense) : c'est la vue trésorerie."])


def budget(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    bva = xs.budget_vs_actual(db, first, last, wh)
    rows = [{**r, "state": "Dépassé" if r["pct"] and r["pct"] > 100 else "Sans budget" if r["pct"] is None else "OK"}
            for r in bva["rows"]]
    return ReportResult(
        title="Budget et réalisations", subtitle=_sub(first, last, wh, L) + f" · mois {', '.join(bva['months'])}",
        kpis=[Kpi("Budget", bva["budget"]), Kpi("Réalisé", bva["actual"]),
              Kpi("Écart", bva["gap"], tone="bad" if bva["gap"] > 0 else "ok"),
              Kpi("Exécution", bva["pct"], kind="pct", tone="bad" if (bva["pct"] or 0) > 100 else None)],
        sections=[Section("Par catégorie", [Column("label", "Catégorie"), Column("budget", "Budget", "money"),
                                            Column("actual", "Réalisé", "money"), Column("gap", "Écart", "money"),
                                            Column("pct", "Exécution", "pct"), Column("state", "État")], rows,
                          primary=True, totals={"label": "Total", "budget": bva["budget"], "actual": bva["actual"],
                                                "gap": bva["gap"]})],
        notes=["Budget des mois entiers couverts par la période ; réalisé = charges constatées de ces mois.",
               "Écart positif = dépassement."])


def recurring(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    L = _labels(db)
    rate = xs.rate_for(db, tenant.id, "USD")
    recs = db.scalars(select(ExpenseRecurrence).order_by(ExpenseRecurrence.is_active.desc(),
                                                         ExpenseRecurrence.description)).all()
    gen = {rid: (_f(a), int(n), mx, mn) for rid, a, n, mx, mn in db.execute(
        select(Expense.recurrence_id, func.sum(Expense.amount), func.count(Expense.id), func.max(Expense.amount),
               func.min(Expense.amount))
        .where(*xs.counted(Expense.recurrence_id.is_not(None), Expense.expense_date >= first,
                           Expense.expense_date <= last)).group_by(Expense.recurrence_id))}
    rows = []
    for r in recs:
        a, n, mx, mn = gen.get(r.id, (0.0, 0, 0, 0))
        rows.append({"description": r.description, "category": L["cats"].get(r.category, r.category),
                     "payee": L["payees"].get(r.payee_id) or "", "frequency": xs.FREQ_LABELS[r.frequency],
                     "amount": f"{_n(_f(r.amount_currency), 2)} {r.currency}",
                     "monthly": round(xs.recurrence_monthly_cost(r, rate if r.currency == "USD" else 1), 2),
                     "annual": round(xs.recurrence_monthly_cost(r, rate if r.currency == "USD" else 1) * 12, 2),
                     "period": round(a, 2), "count": n, "next": r.next_date.isoformat() if r.is_active else None,
                     "active": "Oui" if r.is_active else "Non",
                     "variation": round((_f(mx) - _f(mn)) / _f(mn) * 100, 1) if n > 1 and _f(mn) else None})
    active = [r for r in rows if r["active"] == "Oui"]
    total_all = sum(_f(e.amount) for e in _rows(db, first, last))
    period_rec = sum(r["period"] for r in rows)
    return ReportResult(
        title="Analyse des dépenses récurrentes", subtitle=f"Du {_d(first)} au {_d(last)}",
        kpis=[Kpi("Coût mensuel des récurrences", sum(r["monthly"] for r in active)),
              Kpi("Coût annuel", sum(r["annual"] for r in active)),
              Kpi("Récurrences sur la période", period_rec),
              Kpi("Part des dépenses totales", round(period_rec / total_all * 100, 1) if total_all else None, kind="pct"),
              Kpi("Récurrences actives", len(active), kind="int")],
        sections=[Section("Récurrences", [Column("description", "Libellé"), Column("category", "Catégorie"),
                                          Column("payee", "Bénéficiaire"), Column("frequency", "Fréquence"),
                                          Column("amount", "Montant"), Column("monthly", "Coût mensuel", "money"),
                                          Column("annual", "Coût annuel", "money"),
                                          Column("period", "Sur la période", "money"), Column("count", "Échéances", "int"),
                                          Column("variation", "Écart min/max", "pct"), Column("next", "Prochaine", "date"),
                                          Column("active", "Active")], rows, primary=True)],
        notes=["Coût mensuel : montant ramené au mois selon la fréquence (USD au taux du jour).",
               "Écart min/max : variation des montants générés sur la période (si la récurrence a été modifiée)."],
        landscape=True)


def forecast(db: Session, tenant, p: dict) -> ReportResult:
    months = p.get("months") or 3
    fc = xs.forecast(db, tenant.id, months, warehouse_id=p.get("warehouse_id"))
    cols = [Column("label", "Catégorie")] + [Column(f"m{i}", m["month"], "money") for i, m in enumerate(fc["months"])] \
        + [Column("total", "Total", "money")]
    rows = [{"label": c["label"], **{f"m{i}": v for i, v in enumerate(c["values"])}, "total": c["total"]}
            for c in fc["by_category"]]
    return ReportResult(
        title="Prévision des dépenses", subtitle=f"{months} prochain(s) mois · {fc['history_months']} mois d'historique",
        kpis=[Kpi(f"Prévu {m['month']}", m["total"], hint=f"{_n(m['low'])} à {_n(m['high'])}")
              for m in fc["months"][:4]],
        sections=[Section("Par mois", [Column("month", "Mois"), Column("total", "Prévu", "money"),
                                       Column("low", "Bas", "money"), Column("high", "Haut", "money"),
                                       Column("recurring", "Dont récurrences connues", "money")], fc["months"]),
                  Section("Par catégorie", cols, rows, primary=True)],
        notes=[f"Méthode : {fc['method']}.", "Fourchette : plus ou moins l'écart type des 6 derniers mois.",
               "Prévision statistique : à confronter aux projets connus (embauche, déménagement, hausse de loyer)."],
        landscape=True)


def income_statement(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    wh = p.get("warehouse_id")
    L = _labels(db)
    pn = xs.pnl(db, tenant.id, first, last, wh)
    rows = [{"label": "Chiffre d'affaires net", "amount": pn["revenue"], "pct": 100.0 if pn["revenue"] else None},
            {"label": "Coût des marchandises vendues", "amount": -pn["cost_of_goods"],
             "pct": round(pn["cost_of_goods"] / pn["revenue"] * 100, 2) if pn["revenue"] else None},
            {"label": "Marge brute", "amount": pn["gross_margin"], "pct": pn["gross_margin_pct"]}]
    rows += [{"label": f"  {c['label']}", "amount": -c["amount"],
              "pct": round(c["amount"] / pn["revenue"] * 100, 2) if pn["revenue"] else None} for c in pn["expenses"]]
    rows += [{"label": "Total charges d'exploitation", "amount": -pn["operating_expenses"],
              "pct": round(pn["operating_expenses"] / pn["revenue"] * 100, 2) if pn["revenue"] else None},
             {"label": "Résultat d'exploitation simplifié", "amount": pn["operating_result"],
              "pct": pn["operating_margin_pct"]}]
    return ReportResult(
        title="Compte de résultat et rentabilité", subtitle=_sub(first, last, wh, L),
        kpis=[Kpi("Chiffre d'affaires net", pn["revenue"]), Kpi("Marge brute", pn["gross_margin"]),
              Kpi("Taux de marge brute", pn["gross_margin_pct"], kind="pct"),
              Kpi("Charges d'exploitation", pn["operating_expenses"]),
              Kpi("Résultat d'exploitation", pn["operating_result"],
                  tone="ok" if pn["operating_result"] >= 0 else "bad"),
              Kpi("Marge d'exploitation", pn["operating_margin_pct"], kind="pct"),
              Kpi("Seuil de rentabilité (CA)", pn["break_even_revenue"])],
        sections=[Section("Compte de résultat simplifié", [Column("label", "Poste"), Column("amount", "HTG", "money"),
                                                           Column("pct", "% du CA", "pct")], rows, primary=True),
                  Section("Pour information", [Column("label", "Élément"), Column("amount", "HTG", "money")],
                          [{"label": "Achats de marchandises reçus (entrés en stock, hors charges)",
                            "amount": pn["purchases_received"]},
                           {"label": "Charges fixes", "amount": pn["fixed_expenses"]},
                           {"label": "Charges variables", "amount": pn["variable_expenses"]}])],
        notes=[pn["note"], "Chiffre d'affaires net = ventes hors taxes après remises (caisse et délivrances).", NOTE])

