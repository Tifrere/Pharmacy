"use client";
import { tx } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Pill, btn, btnMain, input, num, pct } from "@/components/intel/ui";

/* Modèles IA personnalisés : réglages du modèle de prévision de la pharmacie (testés avant d'être enregistrés)
   et réglages article par article (débit manuel, moyenne simple, coefficient de campagne ou d'épidémie). */

type Period = { label: string; from: string; to: string };
type Settings = {
  profile: string; service_level: number; review_days: number; use_weekday: boolean; use_annual: boolean;
  intermittent_threshold: number; holding_rate: number; excluded_periods: Period[]; customized?: boolean;
};
type Override = { item_type: string; item_id: string; name: string; method: string; manual_daily: number | null; multiplier: number | null; mult_from: string | null; mult_to: string | null; note: string | null };
type Models = { settings: Settings; profiles: { code: string; label: string; help: string }[]; overrides: Override[] };
type Eval = { items_measured: number; wape: number | null; naive_wape: number | null; better_than_naive: number };
type Item = { item_type: string; item_id: string; name: string; avg_daily: number; method_label: string };

const METHOD: Record<string, string> = { auto: tx("Automatique"), moyenne: tx("Moyenne des 8 semaines"), manuel: tx("Débit fixé à la main") };

export default function ModelesIaPage() {
  const [m, setM] = useState<Models | null>(null);
  const [s, setS] = useState<Settings | null>(null);
  const [ev, setEv] = useState<{ current: Eval; proposed: Eval; standard: Eval } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { const d = await apiFetch<Models>("/api/v1/intelligence/models"); setM(d); setS(d.settings); setErr(null); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (!s || !m) return <AppShell><Page>{err ? <Notice kind="error">{err}</Notice> : <p className="text-sm text-nx-mute">{tx("Chargement…")}</p>}</Page></AppShell>;

  const up = (patch: Partial<Settings>) => { setS({ ...s, ...patch }); setEv(null); };
  const body = () => JSON.stringify({ ...s, customized: undefined });
  const test = async () => {
    setBusy(true);
    try { setEv(await apiFetch("/api/v1/intelligence/models/evaluate", { method: "POST", body: body() })); setErr(null); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
  };
  const save = async () => {
    try { await apiFetch("/api/v1/intelligence/models/settings", { method: "PUT", body: body() }); setMsg(tx("Modèle enregistré : prévisions, seuils et alertes l'utilisent dès maintenant.")); load(); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  };

  return (
    <AppShell>
      <Page>
        <Header section={tx("Intelligence")} title={tx("Modèles IA personnalisés")}
                sub={<>{tx("Le modèle de prévision de votre pharmacie : utilisé par")} <Link className="text-nx-cyan hover:underline" href="/pharmacy-ai">{tx("Pharmacy AI")}</Link>{tx(", l'optimisation des stocks, le réseau et les alertes")}{s.customized ? "" : tx(" · réglages standard")}</>} />
        {err && <Notice kind="error">{err}</Notice>}
        {msg && <Notice kind="ok">{msg}</Notice>}

        <section className="grid gap-5 xl:grid-cols-[1fr_420px]">
          <div className="space-y-5 rounded-xl border border-nx-line bg-nx-panel p-5">
            <div>
              <h2 className="mb-2 font-semibold">{tx("Réactivité du modèle")}</h2>
              <div className="grid gap-2 md:grid-cols-3" role="radiogroup" aria-label={tx("Profil du modèle")}>
                {m.profiles.map((p) => (
                  <button key={p.code} role="radio" aria-checked={s.profile === p.code} onClick={() => up({ profile: p.code })}
                          className={`rounded-lg border p-3 text-left text-sm transition ${s.profile === p.code ? "border-nx-cyan bg-nx-cyan/10" : "border-nx-line hover:border-nx-cyan/60"}`}>
                    <div className="font-medium">{p.label}</div><div className="mt-1 text-xs text-nx-mute">{p.help}</div>
                  </button>
                ))}
              </div>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="text-sm">{tx("Taux de service visé")}
                <select value={s.service_level} onChange={(e) => up({ service_level: Number(e.target.value) })} className={`${input} mt-1 block w-full`}>
                  {[0.9, 0.95, 0.98, 0.99].map((v) => <option key={v} value={v}>{Math.round(v * 100)} % {v === 0.95 ? "(standard)" : v >= 0.98 ? tx("(plus de stock de sécurité)") : tx("(moins de stock)")}</option>)}
                </select>
                <span className="mt-1 block text-xs text-nx-mute">{tx("Probabilité de ne pas tomber en rupture pendant le délai fournisseur.")}</span>
              </label>
              <label className="text-sm">{tx("Commande tous les (jours)")}
                <input type="number" min={1} max={90} value={s.review_days} onChange={(e) => up({ review_days: Number(e.target.value) || 1 })} className={`${input} mt-1 block w-full`} />
                <span className="mt-1 block text-xs text-nx-mute">{tx("Fixe l'écart entre min et max.")}</span>
              </label>
              <label className="text-sm">{tx("Ventes rares à partir de")}
                <select value={s.intermittent_threshold} onChange={(e) => up({ intermittent_threshold: Number(e.target.value) })} className={`${input} mt-1 block w-full`}>
                  {[0.4, 0.5, 0.6, 0.7, 0.8].map((v) => <option key={v} value={v}>{Math.round(v * 100)} {tx("% de jours sans vente")}</option>)}
                </select>
              </label>
              <label className="text-sm">{tx("Coût de détention du stock (par an)")}
                <input type="number" min={0} max={100} value={Math.round(s.holding_rate * 100)} onChange={(e) => up({ holding_rate: (Number(e.target.value) || 0) / 100 })} className={`${input} mt-1 block w-full`} />
                <span className="mt-1 block text-xs text-nx-mute">{tx("% de la valeur du stock : argent immobilisé, pertes, stockage.")}</span>
              </label>
            </div>
            <div className="flex flex-wrap gap-6 text-sm">
              <label className="flex items-center gap-2"><input type="checkbox" checked={s.use_weekday} onChange={(e) => up({ use_weekday: e.target.checked })} />{tx("Profil des jours de la semaine")}</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={s.use_annual} onChange={(e) => up({ use_annual: e.target.checked })} />{tx("Saison annuelle (dès 13 mois d'historique)")}</label>
            </div>
            <Periods rows={s.excluded_periods} onChange={(v) => up({ excluded_periods: v })} />
            <div className="flex flex-wrap gap-2 border-t border-nx-line pt-4">
              <button className={btn} onClick={test} disabled={busy}>{busy ? tx("Test en cours…") : tx("Tester ces réglages")}</button>
              <button className={btnMain} onClick={save}>{tx("Enregistrer le modèle")}</button>
            </div>
          </div>

          <aside className="space-y-3 rounded-xl border border-nx-line bg-nx-panel p-5">
            <h2 className="font-semibold">{tx("Test sur vos ventes")}</h2>
            <p className="text-xs text-nx-mute">{tx("On prévoit les 4 dernières semaines sans les voir et on compare à ce qui s'est vendu. Erreur = écart sur les totaux hebdomadaires, pondéré par les volumes (plus bas = mieux).")}</p>
            {!ev && <p className="text-sm text-nx-mute">{tx("Cliquez « Tester ces réglages ».")}</p>}
            {ev && (
              <table className="w-full text-sm">
                <thead className="text-xs uppercase tracking-wide text-nx-mute"><tr><th className="text-left">{tx("Modèle")}</th><th className="text-right">{tx("Erreur")}</th><th className="text-right">{tx("Mieux que la moyenne")}</th></tr></thead>
                <tbody className="divide-y divide-nx-line">
                  {([[tx("Réglages proposés"), ev.proposed], [tx("Modèle actuel"), ev.current], [tx("Standard"), ev.standard]] as const).map(([l, e]) => (
                    <tr key={l} className={l === "Réglages proposés" ? "font-medium" : ""}>
                      <td className="py-2">{l}</td><td className="text-right tabular-nums">{e.wape === null ? "—" : pct(e.wape * 100, 0)}</td>
                      <td className="text-right tabular-nums">{e.items_measured ? `${e.better_than_naive}/${e.items_measured}` : "—"}</td>
                    </tr>
                  ))}
                  <tr className="text-nx-mute"><td className="py-2">{tx("Moyenne simple")}</td><td className="text-right tabular-nums">{ev.current.naive_wape === null ? "—" : pct(ev.current.naive_wape * 100, 0)}</td><td /></tr>
                </tbody>
              </table>
            )}
            {ev && ev.proposed.wape !== null && ev.current.wape !== null && (
              <Notice kind={ev.proposed.wape <= ev.current.wape ? "ok" : "warn"}>
                {ev.proposed.wape <= ev.current.wape ? tx("Les réglages proposés font aussi bien ou mieux que le modèle actuel.") : tx("Le modèle actuel était plus précis sur la période testée.")}
                {" "}{tx("Le taux de service et la période de revue ne changent pas l'erreur : ils règlent le stock de sécurité et le max.")}
              </Notice>
            )}
            {ev && ev.current.items_measured === 0 && <Notice kind="warn">{tx("Pas encore assez d'historique (8 semaines par article) pour mesurer.")}</Notice>}
          </aside>
        </section>

        <Overrides list={m.overrides} onChanged={(t) => { setMsg(t); load(); }} onError={setErr} />
      </Page>
    </AppShell>
  );
}

function Periods({ rows, onChange }: { rows: Period[]; onChange: (v: Period[]) => void }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <div><span className="text-sm font-medium">{tx("Périodes à ignorer")}</span><span className="ml-2 text-xs text-nx-mute">{tx("fermeture, grève, « peyi lòk », inventaire : remplacées par des jours comparables")}</span></div>
        <button className="text-xs text-nx-cyan hover:underline" onClick={() => onChange([...rows, { label: tx("Fermeture"), from: "", to: "" }])}>{tx("+ Ajouter")}</button>
      </div>
      {rows.map((r, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <input aria-label={tx("Motif")} value={r.label} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} className={`${input} w-48`} />
          <input aria-label={tx("Du")} type="date" value={r.from} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, from: e.target.value } : x)))} className={input} />
          <input aria-label={tx("Au")} type="date" value={r.to} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, to: e.target.value } : x)))} className={input} />
          <button className="text-xs text-nx-mute hover:text-nx-hot" onClick={() => onChange(rows.filter((_, j) => j !== i))}>{tx("Retirer")}</button>
        </div>
      ))}
    </div>
  );
}

function Overrides({ list, onChanged, onError }: { list: Override[]; onChanged: (m: string) => void; onError: (m: string) => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [f, setF] = useState({ key: "", method: "auto", manual_daily: "", multiplier: "", mult_from: "", mult_to: "", note: "" });
  useEffect(() => { apiFetch<{ items: Item[] }>("/api/v1/ai/forecast").then((d) => setItems(d.items)).catch(() => {}); }, []);
  const it = items.find((x) => `${x.item_type}:${x.item_id}` === f.key);
  const save = async () => {
    if (!it) return;
    try {
      await apiFetch("/api/v1/intelligence/models/overrides", { method: "PUT", body: JSON.stringify({
        item_type: it.item_type, item_id: it.item_id, method: f.method,
        manual_daily: f.manual_daily ? Number(f.manual_daily.replace(",", ".")) : null,
        multiplier: f.multiplier ? Number(f.multiplier.replace(",", ".")) : null,
        mult_from: f.mult_from || null, mult_to: f.mult_to || null, note: f.note || null }) });
      setF({ key: "", method: "auto", manual_daily: "", multiplier: "", mult_from: "", mult_to: "", note: "" });
      onChanged(tx("Réglage de {0} enregistré.", it.name));
    } catch (e: any) { onError(e?.message ?? tx("Erreur")); }
  };
  const del = async (o: Override) => {
    try { await apiFetch(`/api/v1/intelligence/models/overrides/${o.item_type}/${o.item_id}`, { method: "DELETE" }); onChanged(tx("Réglage de {0} retiré.", o.name)); }
    catch (e: any) { onError(e?.message ?? tx("Erreur")); }
  };
  return (
    <section className="space-y-3 rounded-xl border border-nx-line bg-nx-panel p-5">
      <div>
        <h2 className="font-semibold">{tx("Réglages par article")}</h2>
        <p className="text-xs text-nx-mute">{tx("Pour un article que le modèle ne peut pas deviner : lancement, campagne de vaccination, épidémie annoncée, produit en fin de vie.")}</p>
      </div>
      <div className="grid gap-3 md:grid-cols-4">
        <label className="text-xs text-nx-mute md:col-span-2">{tx("Article")}
          <select aria-label={tx("Article")} value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} className={`${input} mt-1 block w-full text-nx-ink`}>
            <option value="">{tx("Choisir…")}</option>
            {items.map((x) => <option key={`${x.item_type}:${x.item_id}`} value={`${x.item_type}:${x.item_id}`}>{x.name} · {num(x.avg_daily, 2)}/jour</option>)}
          </select></label>
        <label className="text-xs text-nx-mute">{tx("Méthode")}
          <select aria-label={tx("Méthode")} value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })} className={`${input} mt-1 block w-full text-nx-ink`}>
            {Object.entries(METHOD).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select></label>
        {f.method === "manuel" && <label className="text-xs text-nx-mute">{tx("Unités par jour")}<input aria-label={tx("Unités par jour")} value={f.manual_daily} onChange={(e) => setF({ ...f, manual_daily: e.target.value })} className={`${input} mt-1 block w-full text-right text-nx-ink`} /></label>}
        <label className="text-xs text-nx-mute">{tx("Coefficient (×)")}<input aria-label={tx("Coefficient")} placeholder={tx("ex. 1,5")} value={f.multiplier} onChange={(e) => setF({ ...f, multiplier: e.target.value })} className={`${input} mt-1 block w-full text-right text-nx-ink`} /></label>
        <label className="text-xs text-nx-mute">{tx("Du")}<input aria-label={tx("Coefficient du")} type="date" value={f.mult_from} onChange={(e) => setF({ ...f, mult_from: e.target.value })} className={`${input} mt-1 block w-full text-nx-ink`} /></label>
        <label className="text-xs text-nx-mute">{tx("Au")}<input aria-label={tx("Coefficient au")} type="date" value={f.mult_to} onChange={(e) => setF({ ...f, mult_to: e.target.value })} className={`${input} mt-1 block w-full text-nx-ink`} /></label>
        <label className="text-xs text-nx-mute md:col-span-2">{tx("Motif")}<input aria-label={tx("Motif du réglage")} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder={tx("ex. campagne choléra annoncée par le MSPP")} className={`${input} mt-1 block w-full text-nx-ink`} /></label>
      </div>
      <button className={btnMain} disabled={!it} onClick={save}>{tx("Enregistrer le réglage")}</button>
      {list.length > 0 && (
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-nx-mute"><tr className="border-b border-nx-line"><th className="py-2">{tx("Article")}</th><th>{tx("Méthode")}</th><th>{tx("Coefficient")}</th><th>{tx("Motif")}</th><th /></tr></thead>
          <tbody className="divide-y divide-nx-line">
            {list.map((o) => (
              <tr key={o.item_id}>
                <td className="py-2 font-medium">{o.name}</td>
                <td>{METHOD[o.method]}{o.method === "manuel" && o.manual_daily !== null && tx(" : {0}/jour", num(o.manual_daily, 2))}</td>
                <td>{o.multiplier ? <Pill cls="border-nx-cyan/40 text-nx-cyan">{tx("×")}{num(o.multiplier, 2)}{o.mult_from && tx(" du {0}", o.mult_from.split("-").reverse().join("/"))}{o.mult_to && tx(" au {0}", o.mult_to.split("-").reverse().join("/"))}</Pill> : "—"}</td>
                <td className="text-xs text-nx-mute">{o.note ?? ""}</td>
                <td className="text-right"><button className="text-xs text-nx-mute hover:text-nx-hot" onClick={() => del(o)}>{tx("Retirer")}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
