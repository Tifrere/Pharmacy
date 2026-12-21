"use client";
import { tx } from "@/lib/i18n";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Pill, Tile, btn, btnMain, htg, input, num, pct } from "@/components/intel/ui";

/* Intelligence multisite : comparaison des sites et transferts recommandés (équilibrage, péremption).
   Les transferts sont créés en brouillon : le site source les expédie, le site destinataire les reçoit. */

type Site = {
  id: string; name: string; type: string; revenue: number; margin: number; margin_pct: number | null; stock_value: number;
  cover_days: number | null; items: number; rupture: number; sous_min: number; excess_value: number; dormant_value: number; availability_pct: number | null;
};
type Reco = {
  kind: "equilibrage" | "peremption"; item_type: string; item_id: string; name: string; regulated: boolean;
  from_warehouse_id: string; from: string; to_warehouse_id: string; to: string; batch_id: string; lot_number: string;
  expiry_date: string; quantity: number; value: number; reason: string; priority: number;
};
type Data = { sites: Site[]; recommendations: Reco[]; totals: { count: number; value: number; ruptures_avoided: number; expiry_value: number } };

const key = (r: Reco) => `${r.from_warehouse_id}:${r.to_warehouse_id}:${r.batch_id}`;

export default function ReseauPage() {
  const [data, setData] = useState<Data | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<React.ReactNode>(null);
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [qty, setQty] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const d = await apiFetch<Data>("/api/v1/intelligence/multisite");
      setData(d); setErr(null);
      setSel(Object.fromEntries(d.recommendations.map((r) => [key(r), r.priority <= 1])));
      setQty(Object.fromEntries(d.recommendations.map((r) => [key(r), String(r.quantity)])));
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const chosen = useMemo(() => (data?.recommendations ?? []).filter((r) => sel[key(r)] && Number(qty[key(r)]) > 0), [data, sel, qty]);
  const maxRev = Math.max(1, ...(data?.sites ?? []).map((s) => s.revenue));

  const create = async () => {
    setBusy(true);
    try {
      const r = await apiFetch<{ transfers: { id: string }[] }>("/api/v1/intelligence/multisite/transfers", {
        method: "POST", body: JSON.stringify({ lines: chosen.map((c) => ({
          from_warehouse_id: c.from_warehouse_id, to_warehouse_id: c.to_warehouse_id, item_type: c.item_type,
          item_id: c.item_id, batch_id: c.batch_id, quantity: Number(qty[key(c)].replace(",", ".")) })) }),
      });
      setMsg(<>{r.transfers.length} {tx("transfert(s) créé(s) en brouillon. À expédier depuis")} <Link className="underline" href="/transfers">{tx("Transferts")}</Link>.</>);
      await load();
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
  };

  const t = data?.totals;
  return (
    <AppShell>
      <Page>
        <Header section={tx("Intelligence")} title={tx("Réseau multisite")} sub={tx("Comparaison des sites sur 30 jours et transferts recommandés entre sites")}
                right={<button className={btn} onClick={load}>{tx("Actualiser")}</button>} />
        {err && <Notice kind="error">{err}</Notice>}
        {msg && <Notice kind="ok">{msg}</Notice>}
        {t && (
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Tile label={tx("Transferts recommandés")} value={String(t.count)} sub={tx("ligne(s) de lot")} tone={t.count ? "amber" : "ok"} />
            <Tile label={tx("Valeur déplacée")} value={htg(t.value)} sub={tx("au coût des lots")} />
            <Tile label={tx("Ruptures évitées")} value={String(t.ruptures_avoided)} sub={tx("sans commande fournisseur")} tone={t.ruptures_avoided ? "ok" : undefined} />
            <Tile label={tx("Péremptions évitées")} value={htg(t.expiry_value)} sub={tx("lots envoyés là où ils se vendent")} />
          </section>
        )}

        {data && (
          <section>
            <h2 className="mb-2 font-semibold">{tx("Comparaison des sites")}</h2>
            <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                  <tr className="border-b border-nx-line">
                    <th className="px-3 py-3">{tx("Site")}</th><th className="w-48">{tx("CA 30 j")}</th><th className="text-right">{tx("Marge")}</th><th className="text-right">{tx("Stock")}</th>
                    <th className="text-right">{tx("Couverture")}</th><th className="text-right">{tx("Disponibilité")}</th><th className="text-right">{tx("Sous min")}</th><th className="px-3 text-right">{tx("Surstock + dormant")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-line">
                  {data.sites.map((s) => (
                    <tr key={s.id}>
                      <td className="px-3 py-2"><div className="font-medium">{s.name}</div><div className="text-xs text-nx-mute">{s.type} · {s.items} article(s)</div></td>
                      <td className="py-2 pr-4">
                        <div className="tabular-nums">{htg(s.revenue)}</div>
                        <div className="mt-1 h-1.5 rounded bg-nx-line"><div className="h-1.5 rounded bg-nx-cyan" style={{ width: `${(s.revenue / maxRev) * 100}%` }} /></div>
                      </td>
                      <td className="py-2 text-right tabular-nums">{pct(s.margin_pct)}</td>
                      <td className="py-2 text-right tabular-nums">{htg(s.stock_value)}</td>
                      <td className="py-2 text-right tabular-nums">{s.cover_days === null ? "—" : `${num(s.cover_days, 0)} j`}</td>
                      <td className={`py-2 text-right tabular-nums ${s.availability_pct !== null && s.availability_pct < 95 ? "text-nx-amber" : ""}`}>{pct(s.availability_pct)}</td>
                      <td className={`py-2 text-right tabular-nums ${s.rupture ? "text-nx-hot" : s.sous_min ? "text-nx-amber" : ""}`}>{s.sous_min + s.rupture}{s.rupture > 0 && <span className="text-xs"> ({s.rupture} rupt.)</span>}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{htg(s.excess_value + s.dormant_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-1 text-xs text-nx-mute">{tx("Disponibilité = part des articles demandés qui ne sont pas en rupture. Couverture = jours de ventes couverts par le stock au coût.")}</p>
          </section>
        )}

        {data && (
          <section className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">{tx("Transferts recommandés")}</h2>
              <button className={btnMain} disabled={busy || chosen.length === 0} onClick={create}>
                {busy ? tx("Création…") : tx("Créer {0} ligne(s) en transferts brouillons", chosen.length)}
              </button>
            </div>
            {data.recommendations.length === 0 ? <Notice kind="ok">{tx("✓ Aucun transfert utile : les stocks sont équilibrés entre les sites.")}</Notice> : (
              <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                    <tr className="border-b border-nx-line"><th className="px-3 py-3" /><th>{tx("Article")}</th><th>{tx("Motif")}</th><th>{tx("De → vers")}</th><th>{tx("Lot")}</th><th className="text-right">{tx("Quantité")}</th><th className="px-3 text-right">{tx("Valeur")}</th></tr>
                  </thead>
                  <tbody className="divide-y divide-nx-line">
                    {data.recommendations.map((r) => {
                      const k = key(r);
                      return (
                        <tr key={k} className="align-top">
                          <td className="px-3 py-2"><input type="checkbox" aria-label={tx("Sélectionner {0} vers {1}", r.name, r.to)} checked={!!sel[k]} onChange={(e) => setSel({ ...sel, [k]: e.target.checked })} /></td>
                          <td className="py-2"><div className="font-medium">{r.name}</div>
                            {r.regulated && <Pill cls="border-nx-amber/50 text-nx-amber" title={tx("Sortie et entrée à inscrire au registre")}>{tx("réglementé : registre")}</Pill>}
                            <div className="mt-0.5 max-w-md text-xs text-nx-mute">{r.reason}</div></td>
                          <td className="py-2"><Pill cls={r.kind === "peremption" ? "border-nx-amber/50 text-nx-amber" : r.priority === 0 ? "border-nx-hot/50 text-nx-hot" : "border-nx-cyan/40 text-nx-cyan"}>
                            {r.kind === "peremption" ? tx("Péremption") : r.priority === 0 ? tx("Rupture") : tx("Équilibrage")}</Pill></td>
                          <td className="py-2 text-xs">{r.from}<div className="text-nx-mute">→ {r.to}</div></td>
                          <td className="py-2 text-xs">{r.lot_number}<div className="text-nx-mute">exp. {r.expiry_date.slice(8, 10)}/{r.expiry_date.slice(5, 7)}/{r.expiry_date.slice(0, 4)}</div></td>
                          <td className="py-2 text-right"><input aria-label={tx("Quantité {0}", r.name)} value={qty[k] ?? ""} onChange={(e) => setQty({ ...qty, [k]: e.target.value })} className={`${input} w-20 text-right tabular-nums`} /></td>
                          <td className="px-3 py-2 text-right tabular-nums">{htg(r.value)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-xs text-nx-mute">{tx("Lots choisis en FEFO avec au moins 30 jours de validité. Rien ne bouge avant l'expédition par le site source.")}</p>
          </section>
        )}
      </Page>
    </AppShell>
  );
}
