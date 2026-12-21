"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, logout } from "@/lib/api";

type Counts = { medications: number; products: number; patients: number; customers: number; suppliers: number };

type Item = { label: string; href: string | null; count?: keyof Counts };

// Menu ESPACE PHARMACIE. href null = module prévu, pas encore développé.
const NAV: { section: string; items: Item[] }[] = [
  { section: "Pilotage", items: [
    { label: "Tableau de bord", href: "/dashboard" },
    { label: "Alertes", href: "/alertes" },
    { label: "Rapports", href: "/reports" },
  ] },
  { section: "Référentiels", items: [
    { label: "Médicaments", href: "/medications", count: "medications" },
    { label: "Autres produits", href: "/products", count: "products" },
    { label: "Patients & Clients", href: "/patients", count: "patients" },
    { label: "Fournisseurs", href: "/suppliers", count: "suppliers" },
  ] },
  { section: "Vente & délivrance", items: [
    { label: "Ordonnances", href: "/prescriptions" },
    { label: "Délivrances", href: "/dispensing" },
    { label: "Ventes & POS", href: "/pos" },
    { label: "Médicaments réglementés", href: "/controlled" },
    { label: "Pharmacovigilance", href: "/pharmacovigilance" },
  ] },
  { section: "Stocks & dépôts", items: [
    { label: "Stocks", href: "/stock" },
    { label: "Scanner", href: "/scan" },
    { label: "Entrepôts", href: "/warehouses" },
    { label: "Lots & Péremptions", href: "/batches" },
    { label: "Réservations", href: "/reservations" },
    { label: "Achats", href: "/purchase-orders" },
    { label: "Transferts", href: "/transfers" },
    { label: "Inventaires", href: "/inventories" },
  ] },
  { section: "Caisse & finance", items: [
    { label: "Caisse", href: "/caisse" },
    { label: "Prix & promotions", href: "/prix" },
    { label: "Finance", href: "/finance" },
    { label: "Dépenses & charges", href: "/depenses" },
  ] },
  { section: "Canaux & IA", items: [
    { label: "WhatsApp AI", href: "/whatsapp" },
    { label: "Pharmacy AI", href: "/pharmacy-ai" },
  ] },
  { section: "Intelligence", items: [
    { label: "Optimisation des stocks", href: "/optimisation" },
    { label: "Réseau multisite", href: "/reseau" },
    { label: "Rentabilité", href: "/rentabilite" },
    { label: "Simulation financière", href: "/simulation" },
    { label: "Modèles IA", href: "/modeles-ia" },
  ] },
  { section: "Administration", items: [
    { label: "Conformité", href: "/conformite" },
    { label: "Utilisateurs", href: "/users" },
  ] },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [counts, setCounts] = useState<Counts | null>(null);
  const [alerts, setAlerts] = useState<{ open: number; by_severity: Record<string, number> } | null>(null);

  useEffect(() => {
    if (!localStorage.getItem("access_token")) {
      window.location.href = "/login";
      return;
    }
    apiFetch<Counts>("/api/v1/counts").then(setCounts).catch(() => {});
    // Cloche : compteur des alertes ouvertes, rafraîchi chaque minute et après une action sur la page Alertes
    const poll = () => apiFetch("/api/v1/alerts/summary").then(setAlerts).catch(() => {});
    poll();
    const t = window.setInterval(poll, 60_000);
    window.addEventListener("nx-alerts-changed", poll);
    return () => { window.clearInterval(t); window.removeEventListener("nx-alerts-changed", poll); };
  }, []);
  const critical = alerts?.by_severity?.critical ?? 0;

  return (
    <div className="nx-app flex min-h-screen bg-nx-bg text-nx-ink">
      <aside className="sticky top-0 flex h-screen w-64 shrink-0 flex-col overflow-y-auto border-r border-nx-line bg-nx-bg p-4 text-nx-ink">
        <div className="mb-5">
          <div className="text-lg font-bold tracking-tight">
            NEURYNEX <span className="text-nx-cyan">Pharmacy</span>
          </div>
          <div className="text-xs text-nx-mute">Pharmacy Management &amp; Intelligence</div>
          {alerts && (
            <Link href="/alertes" title="Alertes ouvertes"
                  className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition hover:border-nx-cyan ${
                    critical ? "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" : alerts.open ? "border-nx-amber/40 text-nx-amber" : "border-nx-line text-nx-mute"}`}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
              </svg>
              {alerts.open ? <span><b className="tabular-nums">{alerts.open}</b> alerte(s) ouverte(s){critical ? ` · ${critical} critique(s)` : ""}</span> : <span>Aucune alerte ouverte</span>}
            </Link>
          )}
        </div>
        <nav className="flex-1 space-y-4 text-sm">
          {NAV.map((g) => (
            <div key={g.section}>
              <div className="mb-1 px-3 text-[10px] uppercase tracking-[0.18em] text-nx-mute">{g.section}</div>
              {g.items.map((it) =>
                it.href ? (
                  <Link
                    key={it.label}
                    href={it.href}
                    className={`flex items-center justify-between rounded px-3 py-1.5 transition hover:bg-nx-cyan/10 ${
                      pathname?.startsWith(it.href) ? "bg-nx-cyan/10 text-nx-cyan" : ""
                    }`}
                  >
                    <span>{it.label}</span>
                    {it.count && counts && (
                      <span className="rounded bg-nx-line px-2 py-0.5 text-xs text-nx-mute">{counts[it.count]}</span>
                    )}
                  </Link>
                ) : (
                  <span key={it.label} className="flex justify-between px-3 py-1.5 text-nx-mute/60" title="Module prévu">
                    {it.label}
                    <span className="text-[10px]">bientôt</span>
                  </span>
                ),
              )}
            </div>
          ))}
        </nav>
        <button onClick={logout} className="mt-4 text-left text-xs text-nx-mute hover:text-nx-ink">
          Se déconnecter
        </button>
        <div className="mt-2 text-[10px] text-nx-mute/70">Developed by CARIBEXA</div>
      </aside>
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}
