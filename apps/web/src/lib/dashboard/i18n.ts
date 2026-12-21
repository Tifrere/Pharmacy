import type { AlertKey, Lang } from "./types";

type Dict = {
  title: string;
  subtitle: string;
  network: string;
  period: string;
  days: (n: number) => string;
  live: string;
  updated: (t: string) => string;
  refresh: string;
  rate: string;
  rateDefault: string;
  rateSave: string;
  rateSaved: string;
  rateNotToday: string;
  kpi: {
    sales_today: string;
    stock_value: string;
    active_products: string;
    prescriptions_today: string;
    gross_margin: string;
    stockouts: string;
    tickets: string;
    avg_basket: string;
    vsYesterday: string;
    vsPrevious: string;
    controlled_today: string;
  };
  chart: { title: string; revenue: string; tickets: string; margin_pct: string; showTable: string; hideTable: string; date: string };
  hourly: string;
  alerts: string;
  noAlerts: string;
  alert: Record<AlertKey, string>;
  level: Record<"critical" | "high" | "medium" | "info", string>;
  top: string;
  qty: string;
  controlled: string;
  payments: string;
  payment: Record<string, string>;
  expiring: string;
  daysLeft: (n: number) => string;
  lot: string;
  sites: string;
  siteType: Record<string, string>;
  stock: string;
  revenue: string;
  pipeline: string;
  rxStatus: Record<string, string>;
  poPending: string;
  empty: string;
  loading: string;
  error: string;
  aiNote: string;
};

const fr: Dict = {
  title: "Tableau de bord",
  subtitle: "Pilotage en temps réel · NEURYNEX Pharmacy",
  network: "Tout le réseau",
  period: "Période",
  days: (n) => `${n} j`,
  live: "En direct",
  updated: (t) => `Mis à jour à ${t}`,
  refresh: "Actualiser",
  rate: "Taux du jour",
  rateDefault: "taux par défaut",
  rateSave: "Enregistrer",
  rateSaved: "Taux enregistré",
  rateNotToday: "pas encore saisi aujourd'hui",
  kpi: {
    sales_today: "Ventes du jour",
    stock_value: "Valeur du stock",
    active_products: "Produits actifs",
    prescriptions_today: "Ordonnances du jour",
    gross_margin: "Marge brute",
    stockouts: "Sous le seuil",
    tickets: "tickets",
    avg_basket: "panier moyen",
    vsYesterday: "vs hier même heure",
    vsPrevious: "vs période précédente",
    controlled_today: "sorties réglementées",
  },
  chart: {
    title: "Évolution des ventes",
    revenue: "Chiffre d'affaires",
    tickets: "Tickets",
    margin_pct: "Marge %",
    showTable: "Voir le tableau",
    hideTable: "Voir le graphique",
    date: "Date",
  },
  hourly: "Activité d'aujourd'hui par heure",
  alerts: "Alertes opérationnelles",
  noAlerts: "Aucune alerte. Tout est en ordre.",
  alert: {
    expired: "lots périmés encore en stock",
    controlled_without_witness: "sorties réglementées sans contresignature aujourd'hui",
    out_of_stock: "articles sous le seuil de réapprovisionnement",
    expiring_soon: "lots périment dans 30 jours",
    prescriptions_to_process: "ordonnances à traiter",
    pending_orders: "commandes fournisseurs en attente",
  },
  level: { critical: "Critique", high: "Élevé", medium: "Moyen", info: "Info" },
  top: "Meilleures ventes",
  qty: "qté",
  controlled: "Réglementé",
  payments: "Encaissements par mode",
  payment: {
    cash: "Espèces",
    mobile: "Mobile money (MonCash, NatCash)",
    card: "Carte",
    insurance: "Assurance",
    dispensing_patient: "Part patient (ordonnances)",
  },
  expiring: "Péremptions à venir (60 j)",
  daysLeft: (n) => `J-${n}`,
  lot: "Lot",
  sites: "Officines et dépôts",
  siteType: { main: "Officine", reserve: "Dépôt", ambulatory: "Antenne" },
  stock: "Stock",
  revenue: "CA période",
  pipeline: "Ordonnances ouvertes",
  rxStatus: { received: "Reçues", validated: "Validées", partially_dispensed: "Partielles" },
  poPending: "Commandes en attente",
  empty: "Pas encore de données",
  loading: "Chargement du tableau de bord…",
  error: "Impossible de charger le tableau de bord",
  aiNote: "Indicateurs calculés à partir des opérations enregistrées. Aucune décision de délivrance n'est prise automatiquement.",
};

const en: Dict = {
  title: "Dashboard",
  subtitle: "Real-time management · NEURYNEX Pharmacy",
  network: "Whole network",
  period: "Period",
  days: (n) => `${n} d`,
  live: "Live",
  updated: (t) => `Updated at ${t}`,
  refresh: "Refresh",
  rate: "Today's rate",
  rateDefault: "default rate",
  rateSave: "Save",
  rateSaved: "Rate saved",
  rateNotToday: "not entered yet today",
  kpi: {
    sales_today: "Today's sales",
    stock_value: "Stock value",
    active_products: "Active products",
    prescriptions_today: "Today's prescriptions",
    gross_margin: "Gross margin",
    stockouts: "Below threshold",
    tickets: "receipts",
    avg_basket: "average basket",
    vsYesterday: "vs yesterday same time",
    vsPrevious: "vs previous period",
    controlled_today: "controlled-drug issues",
  },
  chart: {
    title: "Sales trend",
    revenue: "Revenue",
    tickets: "Receipts",
    margin_pct: "Margin %",
    showTable: "Show table",
    hideTable: "Show chart",
    date: "Date",
  },
  hourly: "Today's activity by hour",
  alerts: "Operational alerts",
  noAlerts: "No alerts. Everything is in order.",
  alert: {
    expired: "expired batches still in stock",
    controlled_without_witness: "controlled-drug issues without countersignature today",
    out_of_stock: "items below reorder threshold",
    expiring_soon: "batches expire within 30 days",
    prescriptions_to_process: "prescriptions to process",
    pending_orders: "supplier orders pending",
  },
  level: { critical: "Critical", high: "High", medium: "Medium", info: "Info" },
  top: "Best sellers",
  qty: "qty",
  controlled: "Controlled",
  payments: "Takings by method",
  payment: {
    cash: "Cash",
    mobile: "Mobile money (MonCash, NatCash)",
    card: "Card",
    insurance: "Insurance",
    dispensing_patient: "Patient share (prescriptions)",
  },
  expiring: "Upcoming expiries (60 d)",
  daysLeft: (n) => `D-${n}`,
  lot: "Batch",
  sites: "Pharmacies and warehouses",
  siteType: { main: "Pharmacy", reserve: "Warehouse", ambulatory: "Satellite" },
  stock: "Stock",
  revenue: "Period revenue",
  pipeline: "Open prescriptions",
  rxStatus: { received: "Received", validated: "Validated", partially_dispensed: "Partial" },
  poPending: "Pending orders",
  empty: "No data yet",
  loading: "Loading dashboard…",
  error: "Unable to load the dashboard",
  aiNote: "Indicators computed from recorded operations. No dispensing decision is ever made automatically.",
};

export const DICT: Record<Lang, Dict> = { fr, en };
export type { Dict };
