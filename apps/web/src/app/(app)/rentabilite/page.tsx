"use client";
import { tx } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Tabs, Tile, btn, htg, pct } from "@/components/intel/ui";

/* Rentabilité par pharmacie : compte de résultat par site avec charges directes et charges communes réparties. */

type Item = { item_id: string; name: string; quantity: number; revenue: number; margin: number; margin_pct: number | null };
type Site = {
  warehouse_id: string; name: string; type: string; revenue: number; net_revenue: number; discounts: number; cogs: number; tickets: number;
  losses: number; direct: number; shared: number; gross_margin: number; net_result: number; holding_cost: number; economic_result: number;
  gross_margin_pct: number | null; net_margin_pct: number | null; basket: number | null; roi_stock_pct: number | null; stock_value: number;
  top_items: Item[]; weak_items: Item[];
};
type Data = {
  from: string; to: string; days: number; allocation: string; allocation_label: string; holding_rate: number; shared_expenses: number;
  shared_by_category: Record<string, number>; sites: Site[]; totals: Record<string, number | null>;
};

const iso = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: "America/Port-au-Prince" });
function range(p: string): [string, string] {
  const today = new Date(`${iso(new Date())}T12:00:00`);
  const y = today.getFullYear(), m = today.getMonth();
  if (p === "last") return [iso(new Date(y, m - 1, 1, 12)), iso(new Date(y, m, 0, 12))];
  if (p === "3m") return [iso(new Date(y, m - 3, 1, 12)), iso(new Date(y, m, 0, 12))];
  if (p === "year") return [iso(new Date(y, 0, 1, 12)), iso(today)];
  return [iso(new Date(y, m, 1, 12)), iso(today)];
}
const fr = (s: string) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;

const LINES: { k: keyof Site; label: string; sign?: -1; strong?: boolean; help?: string }[] = [
  { k: "net_revenue", label: tx("CA HT après remises") },
  { k: "cogs", label: tx("Coût des ventes"), sign: -1 },
  { k: "gross_margin", label: tx("Marge brute"), strong: true },
  { k: "losses", label: tx("Pertes (destructions, démarque)"), sign: -1 },
  { k: "direct", label: tx("Charges du site"), sign: -1 },
  { k: "shared", label: tx("Charges communes réparties"), sign: -1 },
  { k: "net_result", label: tx("Résultat net"), strong: true },
  { k: "holding_cost", label: tx("Coût de détention du stock"), sign: -1, help: tx("Immobilisation de la valeur du stock au taux annuel des réglages") },
  { k: "economic_result", label: tx("Résultat économique"), strong: true },
];

export default function RentabilitePage() {
  const [period, setPeriod] = useState<"month" | "last" | "3m" | "year">("month");
  const [allocation, setAllocation] = useState<"revenue" | "equal">("revenue");
  const [data, setData] = useState<Data | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [a, b] = range(period);
    try { setData(await apiFetch<Data>(`/api/v1/intelligence/profitability?from=${a}&to=${b}&allocation=${allocation}`)); setErr(null); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, [period, allocation]);
  useEffect(() => { load(); }, [load]);

  const t = data?.totals;
  const sites = data?.sites ?? [];
  const maxAbs = Math.max(1, ...sites.map((s) => Math.abs(s.net_result)));
  return (
    <AppShell>
      <Page>
        <Header section={tx("Intelligence")} title={tx("Rentabilité par pharmacie")}
                sub={data && <>{tx("Du")} {fr(data.from)} {tx("au")} {fr(data.to)} {tx("· charges communes")} {data.allocation_label}</>}
                right={<button className={btn} onClick={load}>{tx("Actualiser")}</button>} />
        <div className="flex flex-wrap gap-3">
          <Tabs label={tx("Période")} value={period} onChange={setPeriod} options={[["month", tx("Ce mois")], ["last", tx("Mois dernier")], ["3m", tx("3 derniers mois")], ["year", tx("Année")]]} />
          <Tabs label={tx("Répartition des charges communes")} value={allocation} onChange={setAllocation} options={[["revenue", tx("Au prorata du CA")], ["equal", tx("À parts égales")]]} />
        </div>
        {err && <Notice kind="error">{err}</Notice>}
        {t && (
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Tile label="CA HT" value={htg(t.net_revenue as number)} sub={tx("{0} site(s) vendeur(s)", sites.filter((s) => s.revenue > 0).length)} />
            <Tile label={tx("Marge brute")} value={htg(t.gross_margin as number)} sub={pct(t.net_revenue ? ((t.gross_margin as number) / (t.net_revenue as number)) * 100 : null)} />
            <Tile label={tx("Résultat net")} value={htg(t.net_result as number)} sub={tx("marge nette {0}", pct(t.net_margin_pct))} tone={(t.net_result as number) < 0 ? "hot" : "ok"} />
            <Tile label={tx("Charges communes")} value={htg(data!.shared_expenses)} sub={<>{tx("sans site :")} <Link className="text-nx-cyan hover:underline" href="/finance">{tx("rattacher dans Finance")}</Link></>} />
          </section>
        )}

        {sites.length > 0 && (
          <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
            <h2 className="mb-3 font-semibold">{tx("Résultat net par site")}</h2>
            <div className="space-y-2">
              {sites.map((s) => (
                <div key={s.warehouse_id} className="grid grid-cols-[200px_1fr_140px] items-center gap-3 text-sm">
                  <div className="truncate" title={s.name}>{s.name}</div>
                  <div className="relative h-4">
                    <div className="absolute inset-y-0 left-1/2 w-px bg-nx-line" />
                    <div className={`absolute inset-y-0.5 rounded-sm ${s.net_result >= 0 ? "left-1/2 bg-nx-cyan" : "right-1/2 bg-nx-hot"}`}
                         style={{ width: `${(Math.abs(s.net_result) / maxAbs) * 50}%` }} title={htg(s.net_result)} />
                  </div>
                  <div className={`text-right tabular-nums ${s.net_result < 0 ? "text-nx-hot" : ""}`}>{htg(s.net_result)}</div>
                </div>
              ))}
            </div>
          </section>
        )}

        {sites.length > 0 && (
          <section className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                <tr className="border-b border-nx-line"><th className="px-3 py-3">{tx("Compte de résultat")}</th>
                  {sites.map((s) => <th key={s.warehouse_id} className="px-3 text-right">{s.name}<div className="normal-case tracking-normal">{s.type}</div></th>)}
                  <th className="px-3 text-right">{tx("Total")}</th></tr>
              </thead>
              <tbody className="divide-y divide-nx-line">
                {LINES.map((l) => (
                  <tr key={l.k} className={l.strong ? "font-semibold" : ""}>
                    <td className="px-3 py-2" title={l.help}>{l.label}</td>
                    {sites.map((s) => {
                      const v = (s[l.k] as number) * (l.sign ?? 1);
                      return <td key={s.warehouse_id} className={`px-3 text-right tabular-nums ${l.strong && v < 0 ? "text-nx-hot" : ""}`}>{v === 0 ? "—" : htg(v)}</td>;
                    })}
                    <td className="px-3 text-right tabular-nums">{htg(((t?.[l.k as string] as number) ?? 0) * (l.sign ?? 1))}</td>
                  </tr>
                ))}
                <tr className="text-nx-mute"><td className="px-3 py-2">{tx("Marge nette")}</td>{sites.map((s) => <td key={s.warehouse_id} className="px-3 text-right tabular-nums">{pct(s.net_margin_pct)}</td>)}<td className="px-3 text-right tabular-nums">{pct(t?.net_margin_pct)}</td></tr>
                <tr className="text-nx-mute"><td className="px-3 py-2">{tx("Panier moyen")}</td>{sites.map((s) => <td key={s.warehouse_id} className="px-3 text-right tabular-nums">{htg(s.basket)}</td>)}<td /></tr>
                <tr className="text-nx-mute"><td className="px-3 py-2" title={tx("Marge brute annualisée / valeur du stock")}>{tx("Rendement du stock (an)")}</td>{sites.map((s) => <td key={s.warehouse_id} className="px-3 text-right tabular-nums">{pct(s.roi_stock_pct, 0)}</td>)}<td /></tr>
              </tbody>
            </table>
          </section>
        )}

        <section className="grid gap-4 lg:grid-cols-2">
          {sites.filter((s) => s.top_items.length > 0).map((s) => (
            <div key={s.warehouse_id} className="rounded-xl border border-nx-line bg-nx-panel p-4">
              <h3 className="font-semibold">{s.name}</h3>
              <div className="mt-2 grid gap-4 sm:grid-cols-2">
                <ItemList title={tx("Plus forte contribution")} items={s.top_items} />
                <ItemList title={tx("Marge faible (< 10 %)")} items={s.weak_items} empty={tx("Aucun article sous 10 % de marge.")} />
              </div>
            </div>
          ))}
        </section>
        <p className="text-xs text-nx-mute">{tx("Coût des ventes = coût d'achat des lots vendus. Les charges sans site sont réparties")} {data?.allocation_label ?? ""}{tx(". Coût de détention au taux annuel de")} {Math.round((data?.holding_rate ?? 0.2) * 100)} {tx("% (réglable dans Modèles IA).")}</p>
      </Page>
    </AppShell>
  );
}

function ItemList({ title, items, empty }: { title: string; items: Item[]; empty?: string }) {
  return (
    <div>
      <div className="mb-1 text-xs uppercase tracking-wide text-nx-mute">{title}</div>
      {items.length === 0 ? <p className="text-xs text-nx-mute">{empty}</p> : (
        <ul className="space-y-1 text-sm">
          {items.map((i) => (
            <li key={i.item_id} className="flex justify-between gap-2"><span className="truncate">{i.name}</span>
              <span className={`whitespace-nowrap tabular-nums ${i.margin < 0 ? "text-nx-hot" : ""}`}>{htg(i.margin)} <span className="text-xs text-nx-mute">{pct(i.margin_pct, 0)}</span></span></li>
          ))}
        </ul>
      )}
    </div>
  );
}
