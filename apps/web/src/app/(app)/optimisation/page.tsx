"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Pill, Tabs, Tile, btn, btnMain, htg, input, num } from "@/components/intel/ui";

/* Optimisation des stocks : seuils min/max par site calculés sur la prévision, classes ABC/XYZ,
   surstock et stock dormant. Les seuils ne changent que si l'équipe les applique ou les saisit. */

type Row = {
  warehouse_id: string; warehouse: string; site_type: string; item_type: string; item_id: string; name: string; regulated: boolean;
  abc: "A" | "B" | "C"; xyz: "X" | "Y" | "Z"; daily_demand: number; stock: number; incoming: number; cover_days: number | null;
  lead_time_days: number; calc_min: number; calc_max: number; min: number; max: number; policy: "auto" | "manual" | null;
  status: "rupture" | "sous_min" | "surstock" | "dormant" | "ok"; excess_qty: number; unit_cost: number | null; stock_value: number;
  excess_value: number; last_sale: string | null; order_qty: number;
};
type Data = {
  settings: { service_level: number; review_days: number; holding_rate: number; profile: string }; order_site: string | null;
  sites: { id: string; name: string; type: string }[]; rows: Row[];
  totals: { stock_value: number; excess_value: number; dormant_value: number; cash_release: number; holding_cost_year: number; rupture: number; sous_min: number; surstock: number; dormant: number; abc: Record<string, number> };
};

const STATUS: Record<Row["status"], { label: string; icon: string; cls: string }> = {
  rupture: { label: "Rupture", icon: "⛔", cls: "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" },
  sous_min: { label: "Sous le min", icon: "▲", cls: "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" },
  surstock: { label: "Surstock", icon: "◆", cls: "border-nx-cyan/40 text-nx-cyan" },
  dormant: { label: "Dormant", icon: "◇", cls: "border-nx-line text-nx-mute" },
  ok: { label: "Correct", icon: "✓", cls: "border-nx-ok/40 text-nx-ok" },
};

export default function OptimisationPage() {
  const [data, setData] = useState<Data | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [site, setSite] = useState("");
  const [view, setView] = useState<"todo" | "excess" | "all">("todo");
  const [abc, setAbc] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setData(await apiFetch<Data>("/api/v1/intelligence/stock-optimization")); setErr(null); } catch (e: any) { setErr(e?.message ?? "Erreur"); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => (data?.rows ?? []).filter((r) =>
    (!site || r.warehouse_id === site) && (!abc || r.abc === abc) && r.name.toLowerCase().includes(q.toLowerCase()) &&
    (view === "all" || (view === "todo" ? ["rupture", "sous_min"].includes(r.status) : ["surstock", "dormant"].includes(r.status)))), [data, site, abc, q, view]);

  const apply = async () => {
    setBusy(true);
    try {
      const r = await apiFetch<{ applied: number }>("/api/v1/intelligence/stock-optimization/apply", { method: "POST", body: JSON.stringify({}) });
      setMsg(`${r.applied} seuil(s) calculé(s) appliqué(s). Les seuils saisis à la main sont conservés.`); await load();
    } catch (e: any) { setErr(e?.message ?? "Erreur"); } finally { setBusy(false); }
  };

  const t = data?.totals;
  return (
    <AppShell>
      <Page>
        <Header section="Intelligence" title="Optimisation des stocks"
                sub={data && <>Taux de service {Math.round(data.settings.service_level * 100)} % · commande tous les {data.settings.review_days} j · réglages dans <Link className="text-nx-cyan hover:underline" href="/modeles-ia">Modèles IA</Link></>}
                right={<><button className={btn} onClick={load}>Actualiser</button><button className={btnMain} onClick={apply} disabled={busy}>{busy ? "Application…" : "Appliquer les seuils calculés"}</button></>} />
        {err && <Notice kind="error">{err}</Notice>}
        {msg && <Notice kind="ok">{msg}</Notice>}
        {t && (
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Tile label="À réapprovisionner" value={String(t.rupture + t.sous_min)} sub={`${t.rupture} rupture(s) · ${t.sous_min} sous le min`} tone={t.rupture ? "hot" : t.sous_min ? "amber" : "ok"} />
            <Tile label="Valeur du stock" value={htg(t.stock_value)} sub={`A : ${t.abc.A} · B : ${t.abc.B} · C : ${t.abc.C} article(s)`} />
            <Tile label="Surstock + dormant" value={htg(t.cash_release)} sub={`${t.surstock} en surstock · ${t.dormant} dormant(s) : trésorerie libérable`} tone={t.cash_release ? "amber" : undefined} />
            <Tile label="Coût de détention évitable" value={htg(t.holding_cost_year)} sub={`par an, au taux de ${Math.round((data!.settings.holding_rate) * 100)} %`} />
          </section>
        )}
        <Notice>
          <b className="text-nx-ink">Min</b> = demande prévue pendant le délai fournisseur + stock de sécurité ; <b className="text-nx-ink">max</b> = min + demande jusqu&apos;à la commande suivante.
          Classe <b className="text-nx-ink">A</b> = articles qui font 80 % de la valeur consommée, à surveiller de près ; <b className="text-nx-ink">X/Y/Z</b> = demande régulière, variable ou erratique.
          {data?.order_site && <> Les commandes fournisseur en cours sont comptées pour « {data.order_site} ».</>}
        </Notice>

        <div className="flex flex-wrap items-center gap-3">
          <Tabs label="Vue" value={view} onChange={setView} options={[["todo", "À réapprovisionner"], ["excess", "Surstock & dormant"], ["all", "Tout"]]} />
          <select aria-label="Site" value={site} onChange={(e) => setSite(e.target.value)} className={input}>
            <option value="">Tous les sites</option>
            {data?.sites.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.type})</option>)}
          </select>
          <select aria-label="Classe ABC" value={abc} onChange={(e) => setAbc(e.target.value)} className={input}>
            <option value="">Classes A, B, C</option><option value="A">Classe A</option><option value="B">Classe B</option><option value="C">Classe C</option>
          </select>
          <input aria-label="Rechercher" placeholder="Rechercher un article…" value={q} onChange={(e) => setQ(e.target.value)} className={`${input} w-56`} />
          <span className="text-xs text-nx-mute">{rows.length} ligne(s)</span>
        </div>

        {data && rows.length === 0 && <Notice kind="ok">✓ Rien à signaler dans cette vue.</Notice>}
        {rows.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                <tr className="border-b border-nx-line">
                  <th className="px-3 py-3">Article</th><th>Site</th><th className="text-right">Prévu/jour</th><th className="text-right">Stock</th>
                  <th className="text-right">Couverture</th><th className="text-right">Min</th><th className="text-right">Max</th><th className="pl-4">Statut</th>
                  <th className="px-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-line">
                {rows.map((r) => {
                  const k = `${r.warehouse_id}:${r.item_id}`;
                  return (
                    <tr key={k} className="align-top">
                      <td className="px-3 py-2">
                        <div className="font-medium">{r.name}</div>
                        <div className="mt-0.5 flex flex-wrap gap-1">
                          <Pill cls={r.abc === "A" ? "border-nx-cyan/50 text-nx-cyan" : undefined} title="Classe ABC (valeur consommée)">{r.abc}{r.xyz}</Pill>
                          {r.regulated && <Pill cls="border-nx-amber/50 text-nx-amber">réglementé</Pill>}
                          <span className="text-xs text-nx-mute">délai {r.lead_time_days} j</span>
                        </div>
                      </td>
                      <td className="py-2 text-xs">{r.warehouse}<div className="text-nx-mute">{r.site_type}</div></td>
                      <td className="py-2 text-right tabular-nums">{num(r.daily_demand, 2)}</td>
                      <td className="py-2 text-right tabular-nums">{num(r.stock)}{r.incoming > 0 && <div className="text-xs text-nx-mute">+{num(r.incoming)} attendus</div>}</td>
                      <td className="py-2 text-right tabular-nums">{r.cover_days === null ? "—" : `${num(r.cover_days, 0)} j`}</td>
                      <td className="py-2 text-right tabular-nums">{num(r.min, 0)}</td>
                      <td className="py-2 text-right tabular-nums">{num(r.max, 0)}
                        <div className="text-[11px] text-nx-mute">{r.policy === "manual" ? "saisi" : r.policy === "auto" ? "appliqué" : `calculé`}</div></td>
                      <td className="py-2 pl-4"><Pill cls={STATUS[r.status].cls}><span aria-hidden>{STATUS[r.status].icon}</span>{STATUS[r.status].label}</Pill></td>
                      <td className="px-3 py-2 text-right">
                        <div className="text-xs">
                          {r.order_qty > 0 && <>Compléter de <b className="tabular-nums">{num(r.order_qty, 0)}</b></>}
                          {r.status === "surstock" && <>Excédent {num(r.excess_qty, 0)} · {htg(r.excess_value)}</>}
                          {r.status === "dormant" && <>Aucune vente {r.last_sale ? `depuis le ${r.last_sale.slice(8, 10)}/${r.last_sale.slice(5, 7)}` : "sur 15 mois"} · {htg(r.excess_value)}</>}
                        </div>
                        <button className="mt-1 text-xs text-nx-cyan hover:underline" onClick={() => setEdit(edit === k ? null : k)}>Seuils…</button>
                        {edit === k && <PolicyEditor r={r} onDone={(m) => { setEdit(null); setMsg(m); load(); }} onError={setErr} />}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-xs text-nx-mute">
          Pour les écarts entre sites, voir <Link className="text-nx-cyan hover:underline" href="/reseau">Réseau multisite</Link> (transferts recommandés) ; pour commander, <Link className="text-nx-cyan hover:underline" href="/pharmacy-ai">Pharmacy AI</Link>.
        </p>
      </Page>
    </AppShell>
  );
}

function PolicyEditor({ r, onDone, onError }: { r: Row; onDone: (m: string) => void; onError: (m: string) => void }) {
  const [mn, setMn] = useState(String(r.min));
  const [mx, setMx] = useState(String(r.max));
  const key = { warehouse_id: r.warehouse_id, item_type: r.item_type, item_id: r.item_id };
  const save = async () => {
    try {
      await apiFetch("/api/v1/intelligence/stock-policies", { method: "PUT", body: JSON.stringify({ ...key, min_qty: Number(mn.replace(",", ".")), max_qty: Number(mx.replace(",", ".")) }) });
      onDone(`Seuils de ${r.name} (${r.warehouse}) enregistrés.`);
    } catch (e: any) { onError(e?.message ?? "Erreur"); }
  };
  const reset = async () => {
    try {
      await apiFetch(`/api/v1/intelligence/stock-policies/${r.warehouse_id}/${r.item_type}/${r.item_id}`, { method: "DELETE" });
      onDone(`Seuils de ${r.name} : retour au calcul automatique.`);
    } catch (e: any) { onError(e?.message ?? "Erreur"); }
  };
  return (
    <div className="mt-2 flex flex-wrap items-end justify-end gap-2 text-left text-xs">
      <label>Min<input aria-label="Min" value={mn} onChange={(e) => setMn(e.target.value)} className={`${input} ml-1 w-16 text-right`} /></label>
      <label>Max<input aria-label="Max" value={mx} onChange={(e) => setMx(e.target.value)} className={`${input} ml-1 w-16 text-right`} /></label>
      <button className={btnMain} onClick={save}>OK</button>
      {r.policy && <button className={btn} onClick={reset} title={`Calculé : ${r.calc_min} / ${r.calc_max}`}>Automatique</button>}
    </div>
  );
}
