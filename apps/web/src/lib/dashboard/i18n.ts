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

// Kreyòl ayisyen : traduction de travail, à faire relire par l'équipe pilote.
const ht: Dict = {
  title: "Tablo bò",
  subtitle: "Swivi an tan reyèl · NEURYNEX Pharmacy",
  network: "Tout rezo a",
  period: "Peryòd",
  days: (n) => `${n} j`,
  live: "An dirèk",
  updated: (t) => `Mete ajou a ${t}`,
  refresh: "Rafrechi",
  rate: "To jodi a",
  rateDefault: "to pa defo",
  rateSave: "Anrejistre",
  rateSaved: "To a anrejistre",
  rateNotToday: "poko antre jodi a",
  kpi: {
    sales_today: "Lavant jodi a",
    stock_value: "Valè stòk la",
    active_products: "Pwodwi aktif",
    prescriptions_today: "Òdonans jodi a",
    gross_margin: "Maj brit",
    stockouts: "Anba nivo minimòm",
    tickets: "tikè",
    avg_basket: "mwayèn panye",
    vsYesterday: "konpare ak yè menm lè",
    vsPrevious: "konpare ak peryòd anvan an",
    controlled_today: "sòti medikaman kontwole",
  },
  chart: {
    title: "Evolisyon lavant yo",
    revenue: "Chif dafè",
    tickets: "Tikè",
    margin_pct: "Maj %",
    showTable: "Wè tablo a",
    hideTable: "Wè grafik la",
    date: "Dat",
  },
  hourly: "Aktivite jodi a pa lè",
  alerts: "Alèt operasyonèl",
  noAlerts: "Pa gen alèt. Tout bagay anfòm.",
  alert: {
    expired: "lò ki ekspire deja ki nan stòk la toujou",
    controlled_without_witness: "sòti medikaman kontwole san kontsiyati jodi a",
    out_of_stock: "pwodwi ki anba nivo pou rekòmande",
    expiring_soon: "lò ki pral ekspire nan 30 jou",
    prescriptions_to_process: "òdonans pou trete",
    pending_orders: "kòmand fournisè k ap tann",
  },
  level: { critical: "Kritik", high: "Wo", medium: "Mwayen", info: "Enfo" },
  top: "Pwodwi ki vann plis",
  qty: "kantite",
  controlled: "Kontwole",
  payments: "Lajan ki antre pa mwayen peman",
  payment: {
    cash: "Kach",
    mobile: "Lajan mobil (MonCash, NatCash)",
    card: "Kat",
    insurance: "Asirans",
    dispensing_patient: "Pati pasyan (òdonans)",
  },
  expiring: "Lò ki pral ekspire (60 j)",
  daysLeft: (n) => `J-${n}`,
  lot: "Lò",
  sites: "Famasi ak depo yo",
  siteType: { main: "Famasi", reserve: "Depo", ambulatory: "Antèn" },
  stock: "Stòk",
  revenue: "Chif dafè peryòd la",
  pipeline: "Òdonans ki louvri",
  rxStatus: { received: "Resevwa", validated: "Valide", partially_dispensed: "An pati" },
  poPending: "Kòmand k ap tann",
  empty: "Poko gen done",
  loading: "N ap chaje tablo bò a…",
  error: "Nou pa ka chaje tablo bò a",
  aiNote: "Endikatè yo soti nan operasyon ki anrejistre yo. Sistèm nan pa janm pran desizyon livrezon pou kont li.",
};

export const DICT: Record<Lang, Dict> = { fr, ht };
export type { Dict };
