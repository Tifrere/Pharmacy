"""Catalogue des rapports : déclarations, rapports existants raccordés au moteur, rapports prévus."""
from __future__ import annotations

import csv
import io
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.user import User
from app.services.dashboard_service import _day_start
from app.services.reports import builders as b
from app.services.reports import expenses as xp
from app.services.reports import extra as x
from app.services.reports.engine import Column, Kpi, Param, ReportDefinition, ReportResult, Section

ALL = ["pdf", "xlsx", "csv", "json"]
PERIOD = [Param("date_from", "Du", "date_from"), Param("date_to", "Au", "date_to")]
WAREHOUSE = Param("warehouse_id", "Pharmacie / entrepôt", "warehouse")
DAY = [Param("date", "Journée", "date"), WAREHOUSE]
TODAY_PERIOD = [Param("date_from", "Du", "date_from", default=0), Param("date_to", "Au", "date_to")]
YEAR = [Param("date_from", "Du", "date_from", default=364), Param("date_to", "Au", "date_to")]


# ---------------------------------------------------------------- rapports existants raccordés

def stockouts(db: Session, tenant, p: dict) -> ReportResult:
    from app.api.v1.reports import stockout_report
    rep = stockout_report(warehouse_id=p.get("warehouse_id"), db=db, _=None)
    rows = [line.model_dump() for line in rep.lines]
    return ReportResult(
        title="Ruptures de stock",
        subtitle=f"Articles sous le seuil de réapprovisionnement{b._scope(db, p.get('warehouse_id'))}",
        kpis=[Kpi("Lignes en rupture ou sous le seuil", rep.total_lines, "int", tone="bad" if rep.total_lines else "ok"),
              Kpi("Manque total", round(sum(r["shortfall"] for r in rows), 3), "qty")],
        sections=[Section("Articles à commander",
                          [Column("code", "Code"), Column("name", "Article"), Column("warehouse_name", "Entrepôt"),
                           Column("quantity", "Stock", "qty"), Column("reorder_level", "Seuil", "qty"),
                           Column("shortfall", "Manque", "qty"),
                           Column("suggested_order_qty", "Suggestion", "qty")], rows, primary=True)],
        notes=["Suggestion = manque x 1,5 arrondi. Pour un calcul basé sur la demande réelle, voir le rapport "
               "Prévisions Pharmacy AI."],
    )


BUCKETS = {"expired": "Périmé", "j0_j7": "0 à 7 jours", "j8_j30": "8 à 30 jours", "j31_j90": "31 à 90 jours"}


def expiring(db: Session, tenant, p: dict) -> ReportResult:
    from app.api.v1.reports import expiring_report
    horizon = p.get("horizon_days") or 90
    rep = expiring_report(horizon_days=horizon, warehouse_id=p.get("warehouse_id"), db=db, _=None)
    rows = [line.model_dump() | {"bucket_label": BUCKETS.get(line.bucket, line.bucket),
                                 "action": "Retirer et détruire (PV)" if line.days_to_expiry < 0 else
                                 "Promotion ou transfert" if line.days_to_expiry > 30 else
                                 "Écouler en priorité / retour fournisseur"} for line in rep.lines]
    by_bucket = {}
    for r in rows:
        e = by_bucket.setdefault(r["bucket_label"], {"bucket": r["bucket_label"], "lots": 0, "qty": 0.0, "value": 0.0})
        e["lots"] += 1; e["qty"] += r["quantity_remaining"]; e["value"] += r["value_at_cost"]
    return ReportResult(
        title="Péremptions proches",
        subtitle=f"Lots expirant sous {horizon} jours (et déjà périmés){b._scope(db, p.get('warehouse_id'))}",
        kpis=[Kpi("Lots concernés", rep.total_lines, "int"), Kpi("Quantité", rep.total_quantity, "qty"),
              Kpi("Valeur au coût", rep.total_value, tone="warn" if rep.total_value else None)],
        sections=[
            Section("Par échéance", [Column("bucket", "Échéance"), Column("lots", "Lots", "int"),
                                     Column("qty", "Quantité", "qty"), Column("value", "Valeur", "money")],
                    [v | {"value": round(v["value"], 2)} for v in by_bucket.values()]),
            Section("Lots", [Column("lot_number", "Lot"), Column("code", "Code"), Column("name", "Article"),
                             Column("expiry_date", "Péremption", "date"), Column("days_to_expiry", "Jours", "int"),
                             Column("quantity_remaining", "Quantité", "qty"),
                             Column("value_at_cost", "Valeur", "money"), Column("action", "Action recommandée")],
                    rows, primary=True),
        ],
    )


def finance_period(db: Session, tenant, p: dict) -> ReportResult:
    from app.services.finance_service import period_summary
    first, last = b._period(p)
    ps = period_summary(db, tenant.id, first, last)
    k = ps["kpis"]
    return ReportResult(
        title="Chiffre d'affaires et résultat",
        subtitle=f"Période du {b._d(first)} au {b._d(last)}",
        kpis=[Kpi("Chiffre d'affaires TTC", k["revenue"]), Kpi("Taxes collectées", k["taxes_collected"]),
              Kpi("Remises", k["discounts"]), Kpi("Coût des ventes", k["cost_of_goods"]),
              Kpi("Marge brute", k["gross_margin"], hint=f"{k['gross_margin_pct']:.1f} %".replace(".", ",") if k["gross_margin_pct"] else None),
              Kpi("Dépenses", k["expenses"]),
              Kpi("Résultat net simplifié", k["net_result"], tone="ok" if k["net_result"] >= 0 else "bad"),
              Kpi("Créances tiers payant", k["insurance_receivable"])],
        sections=[
            Section("Par jour", [Column("date", "Jour", "date"), Column("revenue", "CA", "money"),
                                 Column("gross_margin", "Marge brute", "money"),
                                 Column("expenses", "Dépenses", "money")], ps["daily"], primary=True,
                    totals={"date": "Total", "revenue": k["revenue"], "expenses": k["expenses"]}),
            Section("Encaissements par mode", [Column("method", "Mode"), Column("amount", "Montant", "money")],
                    [{"method": b.METHOD_LABELS.get(m["method"], m["method"]), "amount": m["amount"]}
                     for m in ps["payments"]]),
            Section("Dépenses par catégorie", [Column("category", "Catégorie"), Column("count", "Nombre", "int"),
                                               Column("amount", "Montant", "money")], ps["expenses_by_category"]),
        ],
        notes=["Résultat net simplifié = marge brute - dépenses saisies dans Finance."],
    )


def controlled_register(db: Session, tenant, p: dict) -> ReportResult:
    from app.services import compliance_service
    first, last = b._period(p)
    text = compliance_service.export_csv(db, first, last)
    reader = list(csv.reader(io.StringIO(text), delimiter=";"))
    keys = ["date", "med", "dci", "lot", "in", "out", "balance", "rx", "prescriber", "operator", "witness", "reason"]
    rows = [dict(zip(keys, r, strict=False)) for r in reader[1:]]
    no_witness = sum(1 for r in rows if r["out"] and not r["witness"] and r["rx"] == "non")
    return ReportResult(
        title="Registre des médicaments réglementés",
        subtitle=f"Période du {b._d(first)} au {b._d(last)} - liste de référence DPM/MT",
        landscape=True,
        kpis=[Kpi("Mouvements", len(rows), "int"),
              Kpi("Médicaments concernés", len({r["med"] for r in rows}), "int"),
              Kpi("Sorties sans ordonnance ni témoin", no_witness, "int", tone="bad" if no_witness else "ok")],
        sections=[Section("Mouvements du registre",
                          [Column("date", "Date"), Column("med", "Médicament"), Column("dci", "DCI"),
                           Column("lot", "Lot"), Column("in", "Entrée", "qty"), Column("out", "Sortie", "qty"),
                           Column("balance", "Solde", "qty"), Column("rx", "Ordonnance"),
                           Column("prescriber", "Prescripteur"), Column("operator", "Opérateur"),
                           Column("witness", "Témoin"), Column("reason", "Motif")],
                          [r | {k: (float(r[k]) if r[k] else None) for k in ("in", "out", "balance")} for r in rows],
                          primary=True)],
        notes=["Registre immuable : les corrections passent par des régularisations avec témoin."],
        signatures=["Pharmacien titulaire", "Inspecteur / auditeur"],
    )


def ai_forecast(db: Session, tenant, p: dict) -> ReportResult:
    from app.services.ai import insights
    s = insights.summary(db)
    urg = {"rupture": "Rupture", "critique": "Critique", "a_prevoir": "À prévoir"}
    tot = s["totals"]
    return ReportResult(
        title="Prévisions Pharmacy AI",
        subtitle="Réapprovisionnement, péremptions et anomalies calculés sur les 8 dernières semaines",
        landscape=True,
        kpis=[Kpi("Ruptures", tot["stockouts"], "int", tone="bad" if tot["stockouts"] else "ok"),
              Kpi("Articles critiques", tot["critical"], "int"),
              Kpi("Budget de commande suggéré", tot["reorder_cost"]),
              Kpi("Valeur à risque de péremption", tot["expiry_value"]),
              Kpi("Anomalies détectées", tot["anomalies"], "int")],
        sections=[
            Section("Réapprovisionnement suggéré",
                    [Column("urgency_label", "Urgence"), Column("name", "Article"),
                     Column("daily_demand", "Demande/jour", "qty"), Column("stock", "Stock", "qty"),
                     Column("on_order", "En commande", "qty"), Column("cover_days", "Couverture", "days"),
                     Column("suggested_qty", "Qté suggérée", "qty"), Column("est_cost", "Coût estimé", "money"),
                     Column("supplier_name", "Fournisseur")],
                    [r | {"urgency_label": urg.get(r["urgency"], r["urgency"])} for r in s["reorder"]], primary=True),
            Section("Lots à risque de péremption",
                    [Column("name", "Article"), Column("lot_number", "Lot"), Column("expiry_date", "Péremption", "date"),
                     Column("quantity", "Stock", "qty"), Column("at_risk_qty", "Qté à risque", "qty"),
                     Column("at_risk_value", "Valeur à risque", "money"), Column("suggestion", "Suggestion")],
                    s["expiry"]),
            Section("Anomalies", [Column("title", "Anomalie"), Column("count", "Cas", "int"),
                                  Column("detail", "Détail")],
                    [{"title": a["title"], "count": len(a["items"]), "detail": a["detail"]} for a in s["anomalies"]]),
        ],
        notes=["Ce sont des suggestions : aucune commande n'est passée et aucune délivrance n'est autorisée par l'IA "
               "sans validation d'un professionnel."],
    )


def audit_log(db: Session, tenant, p: dict) -> ReportResult:
    first, last = b._period(p)
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    users = dict(db.execute(select(User.id, User.full_name)).all())
    rows = []
    for a in db.scalars(select(AuditLog).where(AuditLog.created_at >= start, AuditLog.created_at < end)
                        .order_by(AuditLog.created_at.desc()).limit(20000)):
        rows.append({"at": a.created_at.astimezone(start.tzinfo).isoformat(), "user": users.get(a.user_id, "Système"),
                     "action": a.action, "entity": a.entity, "entity_id": a.entity_id or ""})
    by_action: dict = {}
    for r in rows:
        by_action[r["action"]] = by_action.get(r["action"], 0) + 1
    by_user: dict = {}
    for r in rows:
        by_user[r["user"]] = by_user.get(r["user"], 0) + 1
    return ReportResult(
        title="Journal d'audit",
        subtitle=f"Actions enregistrées du {b._d(first)} au {b._d(last)}",
        kpis=[Kpi("Actions", len(rows), "int"), Kpi("Utilisateurs", len(by_user), "int"),
              Kpi("Types d'action", len(by_action), "int")],
        sections=[
            Section("Par utilisateur", [Column("user", "Utilisateur"), Column("n", "Actions", "int")],
                    [{"user": u, "n": n} for u, n in sorted(by_user.items(), key=lambda kv: -kv[1])]),
            Section("Par type d'action", [Column("action", "Action"), Column("n", "Nombre", "int")],
                    [{"action": a, "n": n} for a, n in sorted(by_action.items(), key=lambda kv: -kv[1])]),
            Section("Journal détaillé", [Column("at", "Date", "datetime"), Column("user", "Utilisateur"),
                                         Column("action", "Action"), Column("entity", "Objet"),
                                         Column("entity_id", "Identifiant")], rows, in_pdf=False, primary=True),
        ],
        notes=["Le détail ligne par ligne figure dans les exports Excel et CSV (20 000 lignes au plus)."],
    )


# ---------------------------------------------------------------- déclarations

def _d(code, title, category, frequency, audience, description, permission, builder=None, params=None,
       formats=None, available=True) -> ReportDefinition:
    return ReportDefinition(code=code, title=title, category=category, frequency=frequency, audience=audience,
                            description=description, permission=permission, formats=formats or ALL,
                            params=params or [], builder=builder, available=available)


REPORTS: list[ReportDefinition] = [
    # Opérationnels
    _d("daily_sales", "Ventes journalières", "operational", "Quotidien", "Pharmacien titulaire, caissier en chef",
       "Clôture de journée : CA, transactions, panier moyen, modes de paiement, top 10, remises, annulations, "
       "écarts de caisse. Détail des tickets pour la comptabilité.", "cash.read", b.daily_sales,
       [Param("date", "Journée", "date"), WAREHOUSE]),
    _d("z_report", "Z de caisse", "operational", "À chaque clôture", "Caissier, superviseur, comptable",
       "Fond de caisse, encaissements par mode, entrées et sorties, espèces attendues et comptées, écart, "
       "cadre de signatures. Relevé X provisoire si la session est ouverte.", "cash.read", b.z_report,
       [Param("session_id", "Session de caisse", "cash_session")], formats=["pdf", "xlsx", "csv", "json"]),
    _d("stockouts", "Ruptures de stock", "operational", "Quotidien", "Gestionnaire de stock, acheteur",
       "Articles sous le seuil de réapprovisionnement, par entrepôt, avec manque et quantité suggérée.",
       "stock.read", stockouts, [WAREHOUSE]),
    _d("expiring", "Péremptions proches", "operational", "Quotidien", "Gestionnaire de stock, pharmacien",
       "Lots périmés et à J-7, J-30, J-90 : quantité, valeur au coût et action recommandée.", "stock.read",
       expiring, [Param("horizon_days", "Horizon (jours)", "int", default=90, min=0, max=365), WAREHOUSE]),
    _d("dispensing_daily", "Délivrance d'ordonnances", "operational", "Quotidien", "Pharmacien, auditeur",
       "Ordonnances reçues, validées, délivrées, rejetées ; substitutions ; contrôles de sécurité ; réglementés.",
       "dispensings.read", x.dispensing_daily, DAY),
    _d("whatsapp_daily", "Activité WhatsApp", "operational", "Quotidien", "Responsable e-commerce, pharmacien",
       "Conversations, messages, demandes créées, transferts au pharmacien, taux de réponse automatique.",
       "whatsapp.read", x.whatsapp_daily, TODAY_PERIOD),
    # Gestion
    _d("finance_period", "Chiffre d'affaires et résultat", "management", "Hebdomadaire / mensuel",
       "Direction, comptable", "CA par jour, encaissements par mode, marge brute, dépenses par catégorie, "
       "résultat simplifié.", "finance.read", finance_period, PERIOD),
    _d("stock_valuation", "Valorisation du stock", "management", "Mensuel", "Gestionnaire de stock, direction",
       "Valeur au coût, quantités, rotation, ruptures, péremptions, détail par entrepôt et par classe ATC. "
       "Possible à une date passée.", "stock.read", b.stock_valuation,
       [Param("as_of", "Stock au", "date"), WAREHOUSE]),
    _d("controlled_register", "Registre des réglementés", "management", "Mensuel + sur contrôle",
       "Pharmacien, autorité de santé, auditeur", "Entrées et sorties par médicament réglementé, lots, "
       "prescripteurs, témoins, soldes.", "controlled.read", controlled_register, PERIOD),
    _d("procurement", "Achats et fournisseurs", "management", "Mensuel", "Acheteur, direction",
       "Commandes par statut, délais de livraison, réceptions partielles, top fournisseurs, écarts de prix.",
       "procurement.read", x.procurement, PERIOD),
    _d("transfers", "Transferts entre établissements", "management", "Mensuel", "Superviseur réseau, auditeur",
       "Transferts par statut, écarts à la réception, réglementés transférés.", "transfers.read", x.transfers, PERIOD),
    _d("inventory_discrepancies", "Écarts d'inventaire", "management", "Par inventaire + mensuel",
       "Superviseur, auditeur", "Valeur théorique et comptée, écarts, top 10 des écarts, validateur.",
       "inventories.read", x.inventory_discrepancies, [*PERIOD, WAREHOUSE]),
    # Stratégiques
    _d("executive_summary", "Synthèse de direction", "strategic", "Mensuel / trimestriel", "Direction, actionnaires",
       "CA, marge, croissance, top 5 articles, patients et fournisseurs, santé du stock, alertes, prévisions IA.",
       "finance.read", b.executive_summary, PERIOD),
    _d("network_performance", "Performance du réseau", "strategic", "Mensuel", "Direction réseau",
       "Classement des pharmacies et dépôts : CA, marge, panier, stock, rotation, ruptures, péremptions.",
       "finance.read", b.network_performance, PERIOD),
    _d("ai_forecast", "Prévisions Pharmacy AI", "strategic", "Mensuel + à la demande", "Direction, acheteur",
       "Réapprovisionnement suggéré, lots à risque de péremption, anomalies.", "ai.read", ai_forecast),
    _d("growth_trends", "Croissance et tendances", "strategic", "Trimestriel", "Direction, marketing",
       "CA mensuel, saisonnalité, patients nouveaux et récurrents, produits en croissance ou en déclin.",
       "finance.read", x.growth_trends, YEAR),
    _d("pharmacovigilance", "Pharmacovigilance", "strategic", "Trimestriel", "Pharmacien, autorité de santé",
       "Effets indésirables déclarés, gravité, délais, transmission aux autorités.", "pharmacovigilance.read",
       x.pharmacovigilance, PERIOD),
    _d("safety_checks", "Sécurité médicamenteuse", "strategic", "Trimestriel", "Pharmacien, qualité",
       "Alertes allergies et interactions, bloquantes ou non, taux de passage outre.", "safety.read",
       x.safety_checks, PERIOD),
    # Conformité
    _d("audit_log", "Journal d'audit", "compliance", "À la demande + mensuel", "Auditeur, autorité",
       "Toutes les actions enregistrées : qui, quand, quoi.", "compliance.read", audit_log, PERIOD),
    _d("recall_impact", "Rappel de lot", "compliance", "Urgence", "Pharmacien, autorité de santé",
       "Pour un lot rappelé : stock restant, quantités vendues ou délivrées, patients et prescripteurs.",
       "compliance.read", x.recall_impact,
       [Param("batch_id", "Lot rappelé", "batch", required=True)]),
    _d("disposals", "Destructions de médicaments", "compliance", "Mensuel", "Pharmacien, autorité",
       "Lots détruits, quantités, motif, méthode, témoin, valeur.", "returns.read", x.disposals, [*PERIOD, WAREHOUSE]),
    _d("patient_data_export", "Export des données d'un patient", "compliance", "À la demande", "Patient, DPO",
       "Toutes les données d'un patient dans un format lisible et portable.", "compliance.read", x.patient_data_export,
       [Param("patient_id", "Patient", "patient", required=True)]),
    _d("data_integrity", "Intégrité des registres", "compliance", "Mensuel", "Auditeur",
       "Contrôle des registres immuables et anomalies détectées.", "compliance.read", x.data_integrity, PERIOD),
]
WEEK = [Param("date_from", "Du", "date_from", default=6), Param("date_to", "Au", "date_to")]
EXP = "Propriétaire, gestionnaire, comptable"
REPORTS += [
    # Dépenses et charges d'exploitation (R24 à R38)
    _d("expenses_daily", "Rapport journalier des dépenses", "expenses", "Quotidien", EXP,
       "Dépenses constatées dans la journée, par catégorie, avec le détail et le reste à payer.", "expenses.read",
       xp.journal("Rapport journalier des dépenses"), [*TODAY_PERIOD, WAREHOUSE]),
    _d("expenses_weekly", "Rapport hebdomadaire des dépenses", "expenses", "Hebdomadaire", EXP,
       "Dépenses des 7 derniers jours par catégorie et détail.", "expenses.read",
       xp.journal("Rapport hebdomadaire des dépenses"), [*WEEK, WAREHOUSE]),
    _d("expenses_monthly", "Rapport mensuel des dépenses", "expenses", "Mensuel", EXP,
       "Dépenses du mois : payées, impayées, fixes, variables, par catégorie, détail.", "expenses.read",
       xp.journal("Rapport mensuel des dépenses"), [*PERIOD, WAREHOUSE]),
    _d("expenses_yearly", "Rapport annuel des dépenses", "expenses", "Annuel", EXP,
       "Dépenses de l'année par mois et par catégorie, détail complet.", "expenses.read",
       xp.journal("Rapport annuel des dépenses"), [*YEAR, WAREHOUSE]),
    _d("expenses_by_category", "Dépenses par catégorie", "expenses", "Mensuel", EXP,
       "Montants, parts et reste à payer par catégorie et sous-catégorie.", "expenses.read", xp.by_category,
       [*PERIOD, WAREHOUSE]),
    _d("expenses_by_payee", "Dépenses par bénéficiaire", "expenses", "Mensuel", EXP,
       "Montants payés et dus à chaque bénéficiaire (bailleur, EDH, prestataires, employés…).", "expenses.read",
       xp.by_payee, [*PERIOD, WAREHOUSE]),
    _d("expenses_by_site", "Dépenses par pharmacie ou dépôt", "expenses", "Mensuel", "Direction réseau, comptable",
       "Charges de chaque site et charges communes, croisées par catégorie.", "expenses.read", xp.by_site, PERIOD),
    _d("expenses_fixed_variable", "Dépenses fixes et variables", "expenses", "Mensuel", EXP,
       "Répartition fixes / variables par catégorie et seuil de rentabilité.", "expenses.read", xp.fixed_variable,
       [*PERIOD, WAREHOUSE]),
    _d("expenses_paid_unpaid", "Dépenses payées et impayées", "expenses", "Hebdomadaire", EXP,
       "Statuts de paiement et liste du reste à payer par échéance.", "expenses.read", xp.paid_unpaid,
       [*PERIOD, WAREHOUSE]),
    _d("expenses_schedule", "Échéancier des dépenses", "expenses", "Hebdomadaire", EXP,
       "Impayés en retard et à venir, récurrences des prochains jours.", "expenses.read", xp.schedule,
       [Param("horizon_days", "Horizon (jours)", "int", default=30, min=1, max=365)]),
    _d("expenses_by_method", "Dépenses par mode de paiement", "expenses", "Mensuel", "Trésorier, comptable",
       "Décaissements par mode (espèces, banque, MonCash, NatCash…) et par source de financement.",
       "expenses.read", xp.by_method, [*PERIOD, WAREHOUSE]),
    _d("expenses_budget", "Budget et réalisations", "expenses", "Mensuel", EXP,
       "Budget, réalisé, écart et taux d'exécution par catégorie.", "expenses.read", xp.budget,
       [*PERIOD, WAREHOUSE]),
    _d("expenses_recurring", "Analyse des dépenses récurrentes", "expenses", "Trimestriel", EXP,
       "Coût mensuel et annuel des engagements récurrents, échéances générées, variations.", "expenses.read",
       xp.recurring, YEAR),
    _d("expenses_forecast", "Prévisions des dépenses", "expenses", "Mensuel", EXP,
       "Charges attendues des prochains mois par catégorie : récurrences connues et part variable estimée.",
       "expenses.read", xp.forecast,
       [Param("months", "Nombre de mois", "int", default=3, min=1, max=12), WAREHOUSE]),
    _d("income_statement", "Compte de résultat et rentabilité", "expenses", "Mensuel", "Propriétaire, comptable",
       "CA net, coût des marchandises vendues, marge brute, charges d'exploitation, résultat d'exploitation, "
       "seuil de rentabilité.", "finance.read", xp.income_statement, [*PERIOD, WAREHOUSE]),
]
BY_CODE = {r.code: r for r in REPORTS}
