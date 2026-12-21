"use client";
import { tx } from "@/lib/i18n";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, logout } from "@/lib/api";
import LangSwitch from "@/components/LangSwitch";

type Counts = { medications: number; products: number; patients: number; customers: number; suppliers: number };

type Item = { label: string; href: string | null; count?: keyof Counts };

// Menu ESPACE PHARMACIE. href null = module prévu, pas encore développé.
const NAV: { section: string; items: Item[] }[] = [
  { section: tx("Pilotage"), items: [
    { label: tx("Tableau de bord"), href: "/dashboard" },
    { label: tx("Alertes"), href: "/alertes" },
    { label: tx("Rapports"), href: "/reports" },
  ] },
  { section: tx("Référentiels"), items: [
    { label: tx("Médicaments"), href: "/medications", count: "medications" },
    { label: tx("Autres produits"), href: "/products", count: "products" },
    { label: tx("Patients & Clients"), href: "/patients", count: "patients" },
    { label: tx("Fournisseurs"), href: "/suppliers", count: "suppliers" },
  ] },
  { section: tx("Vente & délivrance"), items: [
    { label: tx("Ordonnances"), href: "/prescriptions" },
    { label: tx("Délivrances"), href: "/dispensing" },
    { label: tx("Ventes & POS"), href: "/pos" },
    { label: tx("Médicaments réglementés"), href: "/controlled" },
    { label: tx("Pharmacovigilance"), href: "/pharmacovigilance" },
  ] },
  { section: tx("Stocks & dépôts"), items: [
    { label: tx("Stocks"), href: "/stock" },
    { label: tx("Scanner"), href: "/scan" },
    { label: tx("Entrepôts"), href: "/warehouses" },
    { label: tx("Lots & Péremptions"), href: "/batches" },
    { label: tx("Réservations"), href: "/reservations" },
    { label: tx("Achats"), href: "/purchase-orders" },
    { label: tx("Transferts"), href: "/transfers" },
    { label: tx("Inventaires"), href: "/inventories" },
  ] },
  { section: tx("Caisse & finance"), items: [
    { label: tx("Caisse"), href: "/caisse" },
    { label: tx("Prix & promotions"), href: "/prix" },
    { label: tx("Finance"), href: "/finance" },
    { label: tx("Dépenses & charges"), href: "/depenses" },
  ] },
  { section: tx("Canaux & IA"), items: [
    { label: tx("WhatsApp AI"), href: "/whatsapp" },
    { label: tx("Pharmacy AI"), href: "/pharmacy-ai" },
  ] },
  { section: tx("Intelligence"), items: [
    { label: tx("Optimisation des stocks"), href: "/optimisation" },
    { label: tx("Réseau multisite"), href: "/reseau" },
    { label: tx("Rentabilité"), href: "/rentabilite" },
    { label: tx("Simulation financière"), href: "/simulation" },
    { label: tx("Modèles IA"), href: "/modeles-ia" },
  ] },
  { section: tx("Administration"), items: [
    { label: tx("Conformité"), href: "/conformite" },
    { label: tx("Utilisateurs"), href: "/users" },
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
            NEURYNEX <span className="text-nx-cyan">{tx("Pharmacy")}</span>
          </div>
          <div className="text-xs text-nx-mute">{tx("Pharmacy Management & Intelligence")}</div>
          {alerts && (
            <Link href="/alertes" title={tx("Alertes ouvertes")}
                  className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition hover:border-nx-cyan ${
                    critical ? "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" : alerts.open ? "border-nx-amber/40 text-nx-amber" : "border-nx-line text-nx-mute"}`}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
              </svg>
              {alerts.open ? <span><b className="tabular-nums">{alerts.open}</b> {tx("alerte(s) ouverte(s)")}{critical ? tx(" · {0} critique(s)", critical) : ""}</span> : <span>{tx("Aucune alerte ouverte")}</span>}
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
                  <span key={it.label} className="flex justify-between px-3 py-1.5 text-nx-mute/60" title={tx("Module prévu")}>
                    {it.label}
                    <span className="text-[10px]">{tx("bientôt")}</span>
                  </span>
                ),
              )}
            </div>
          ))}
        </nav>
        <LangSwitch className="mt-4 self-start" />
        <button onClick={logout} className="mt-3 text-left text-xs text-nx-mute hover:text-nx-ink">
          {tx("Se déconnecter")}
        </button>
        <div className="mt-2 text-[10px] text-nx-mute/70">{tx("Developed by CARIBEXA")}</div>
      </aside>
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}
