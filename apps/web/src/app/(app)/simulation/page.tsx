"use client";
import { tx } from "@/lib/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Tile, btn, btnMain, htg, htgk, input, num, pct, signed } from "@/components/intel/ui";

/* Simulation financière : un scénario d'hypothèses projeté sur 6 à 36 mois et comparé à la tendance actuelle. */

type Extra = { label: string; amount: number; from_month: number };
type Inv = { label: string; amount: number; month: number };
type Act = { label: string; monthly_revenue: number; margin_pct: number; monthly_costs: number; from_month: number; ramp_months: number };
type Params = {
  horizon: number; base_months: number; volume_pct: number; price_pct: number; elasticity: number; cost_pct: number;
  usd_share_pct: number; fx_pct: number; growth_pct_year: number; expense_pct: number; extra_costs: Extra[]; investments: Inv[]; activities: Act[];
};
type Month = { month: string; label: string; base_sales: number; base_result: number; sales: number; gross_margin: number; expenses: number; investment: number; result: number; cum_base: number; cum: number };
type Result = {
  baseline: { from: string; to: string; months: number; sales_ht: number; cogs: number; expenses: number; seasonal_used: boolean; expenses_by_category: Record<string, number> };
  months: Month[]; payback_month: number | null; sensitivity: { lever: string; label: string; minus: number; plus: number }[];
  totals: { base_sales: number; base_result: number; sales: number; gross_margin: number; expenses: number; investments: number; result: number; cash: number; delta_result: number; gross_margin_pct: number | null; break_even_sales_month: number | null };
};
type Scenario = { id: string; name: string; params: Params };

const DEFAULT: Params = { horizon: 12, base_months: 3, volume_pct: 0, price_pct: 0, elasticity: 0, cost_pct: 0, usd_share_pct: 0, fx_pct: 0,
  growth_pct_year: 0, expense_pct: 0, extra_costs: [], investments: [], activities: [] };
const CYAN = "#22e4ff", MUTE = "#8aa0b8";

export default function SimulationPage() {
  const [p, setP] = useState<Params>(DEFAULT);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [name, setName] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const run = useCallback(async (params: Params) => {
    try { setRes(await apiFetch<Result>("/api/v1/intelligence/simulation/run", { method: "POST", body: JSON.stringify(params) })); setErr(null); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, []);
  useEffect(() => { window.clearTimeout(timer.current); timer.current = window.setTimeout(() => run(p), 350); return () => window.clearTimeout(timer.current); }, [p, run]);
  const loadScenarios = useCallback(() => apiFetch<Scenario[]>("/api/v1/intelligence/simulation/scenarios").then(setScenarios).catch(() => {}), []);
  useEffect(() => { loadScenarios(); }, [loadScenarios]);

  const set = (k: keyof Params) => (v: number) => setP({ ...p, [k]: v });
  const save = async () => {
    try { await apiFetch("/api/v1/intelligence/simulation/scenarios", { method: "POST", body: JSON.stringify({ name: name.trim(), params: p }) }); setMsg(tx("Scénario « {0} » enregistré.", name.trim())); loadScenarios(); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  };
  const del = async (s: Scenario) => { await apiFetch(`/api/v1/intelligence/simulation/scenarios/${s.id}`, { method: "DELETE" }).catch(() => {}); loadScenarios(); };

  const t = res?.totals;
  return (
    <AppShell>
      <Page>
        <Header section={tx("Intelligence")} title={tx("Simulation financière")}
                sub={res && <>{tx("Base : moyenne mensuelle du")} {res.baseline.from.split("-").reverse().join("/")} {tx("au")} {res.baseline.to.split("-").reverse().join("/")} ({htgk(res.baseline.sales_ht)} {tx("de CA HT/mois)")}{res.baseline.seasonal_used ? tx(" · saisonnalité de l'an dernier appliquée") : tx(" · sans saisonnalité (moins d'un an d'historique)")}</>}
                right={<button className={btn} onClick={() => setP(DEFAULT)}>{tx("Réinitialiser")}</button>} />
        {err && <Notice kind="error">{err}</Notice>}
        {msg && <Notice kind="ok">{msg}</Notice>}
        <div className="grid gap-5 2xl:grid-cols-[400px_1fr]">
          <aside className="space-y-4 rounded-xl border border-nx-line bg-nx-panel p-4">
            <h2 className="font-semibold">{tx("Hypothèses")}</h2>
            <div className="grid grid-cols-2 gap-3">
              <Num label={tx("Horizon (mois)")} v={p.horizon} on={set("horizon")} min={6} max={36} step={6} />
              <Num label={tx("Base (derniers mois)")} v={p.base_months} on={set("base_months")} min={1} max={12} />
              <Num label={tx("Volume vendu %")} v={p.volume_pct} on={set("volume_pct")} />
              <Num label={tx("Prix de vente %")} v={p.price_pct} on={set("price_pct")} />
              <Num label={tx("Élasticité prix")} v={p.elasticity} on={set("elasticity")} min={-5} max={0} step={0.1} help={tx("0 = les clients achètent autant ; -0,3 = +10 % de prix fait perdre 3 % de volume")} />
              <Num label={tx("Coût d'achat %")} v={p.cost_pct} on={set("cost_pct")} />
              <Num label={tx("Achats payés en USD %")} v={p.usd_share_pct} on={set("usd_share_pct")} min={0} max={100} />
              <Num label={tx("Hausse du dollar %")} v={p.fx_pct} on={set("fx_pct")} help={tx("Variation du taux HTG/USD (positive = gourde plus faible)")} />
              <Num label={tx("Croissance annuelle %")} v={p.growth_pct_year} on={set("growth_pct_year")} />
              <Num label={tx("Charges %")} v={p.expense_pct} on={set("expense_pct")} />
            </div>
            <ListEditor title={tx("Charges nouvelles (par mois)")} rows={p.extra_costs} onChange={(v) => setP({ ...p, extra_costs: v })}
                        blank={{ label: tx("Nouvel employé"), amount: 25000, from_month: 1 }}
                        fields={[["label", tx("Libellé"), "text"], ["amount", "HTG/mois", "num"], ["from_month", tx("Dès le mois"), "num"]]} />
            <ListEditor title={tx("Investissements")} rows={p.investments} onChange={(v) => setP({ ...p, investments: v })}
                        blank={{ label: tx("Réfrigérateur"), amount: 150000, month: 1 }}
                        fields={[["label", tx("Libellé"), "text"], ["amount", "HTG", "num"], ["month", tx("Mois"), "num"]]} />
            <ListEditor title={tx("Nouvelles activités")} rows={p.activities} onChange={(v) => setP({ ...p, activities: v })}
                        blank={{ label: tx("Nouveau site"), monthly_revenue: 300000, margin_pct: 30, monthly_costs: 80000, from_month: 3, ramp_months: 4 }}
                        fields={[["label", tx("Libellé"), "text"], ["monthly_revenue", tx("CA HT/mois"), "num"], ["margin_pct", tx("Marge %"), "num"], ["monthly_costs", "Charges/mois", "num"], ["from_month", tx("Dès le mois"), "num"], ["ramp_months", tx("Montée (mois)"), "num"]]} />
            <div className="space-y-2 border-t border-nx-line pt-3">
              <div className="flex gap-2">
                <input aria-label={tx("Nom du scénario")} placeholder={tx("Nom du scénario")} value={name} onChange={(e) => setName(e.target.value)} className={`${input} flex-1`} />
                <button className={btnMain} disabled={!name.trim()} onClick={save}>{tx("Enregistrer")}</button>
              </div>
              {scenarios.map((s) => (
                <div key={s.id} className="flex items-center justify-between text-sm">
                  <button className="text-nx-cyan hover:underline" onClick={() => { setP({ ...DEFAULT, ...s.params }); setName(s.name); }}>{s.name}</button>
                  <button className="text-xs text-nx-mute hover:text-nx-hot" onClick={() => del(s)} aria-label={tx("Supprimer {0}", s.name)}>{tx("Supprimer")}</button>
                </div>
              ))}
            </div>
          </aside>

          <div className="min-w-0 space-y-4">
            {t && (
              <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Tile label={tx("CA HT sur {0} mois", p.horizon)} value={htgk(t.sales)} sub={tx("tendance actuelle : {0}", htgk(t.base_sales))} />
                <Tile label={tx("Trésorerie dégagée")} value={htgk(t.cash)} sub={<>{tx("vs tendance :")} <span className={t.delta_result >= 0 ? "text-nx-ok" : "text-nx-hot"}>{signed(t.delta_result)}</span>{t.investments ? tx(" · après {0} investis", htgk(t.investments)) : ""}</>} tone={t.cash < 0 ? "hot" : undefined} />
                <Tile label={tx("Retour sur investissement")} value={t.investments ? (res!.payback_month ? `mois ${res!.payback_month}` : `> ${p.horizon} mois`) : "—"} sub={t.investments ? tx("quand le cumul rattrape la tendance") : tx("aucun investissement saisi")} tone={t.investments && !res!.payback_month ? "amber" : undefined} />
                <Tile label={tx("Seuil de rentabilité")} value={t.break_even_sales_month ? htgk(t.break_even_sales_month) : "—"} sub={tx("de CA HT par mois · marge {0}", pct(t.gross_margin_pct))} />
              </section>
            )}
            {res && <CashChart months={res.months} />}
            {res && res.sensitivity.length > 0 && <Tornado rows={res.sensitivity} />}
            {res && (
              <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                    <tr className="border-b border-nx-line"><th className="px-3 py-2">{tx("Mois")}</th><th className="text-right">CA HT</th><th className="text-right">{tx("Marge brute")}</th><th className="text-right">{tx("Charges")}</th><th className="text-right">{tx("Investissement")}</th><th className="text-right">{tx("Résultat")}</th><th className="text-right">{tx("Tendance")}</th><th className="px-3 text-right">{tx("Cumul")}</th></tr>
                  </thead>
                  <tbody className="divide-y divide-nx-line">
                    {res.months.map((m) => (
                      <tr key={m.month}>
                        <td className="px-3 py-1.5">{m.label}</td><td className="text-right tabular-nums">{htg(m.sales)}</td><td className="text-right tabular-nums">{htg(m.gross_margin)}</td>
                        <td className="text-right tabular-nums">{htg(m.expenses)}</td><td className="text-right tabular-nums">{m.investment ? htg(m.investment) : "—"}</td>
                        <td className={`text-right tabular-nums ${m.result < 0 ? "text-nx-hot" : ""}`}>{htg(m.result)}</td><td className="text-right tabular-nums text-nx-mute">{htg(m.base_result)}</td>
                        <td className={`px-3 text-right tabular-nums ${m.cum < 0 ? "text-nx-hot" : ""}`}>{htg(m.cum)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-xs text-nx-mute">{tx("Projection arithmétique sur les hypothèses saisies, à partir des chiffres réels de la période de base. Ce n'est pas une prévision comptable : à utiliser pour comparer des options.")}</p>
          </div>
        </div>
      </Page>
    </AppShell>
  );
}

function Num({ label, v, on, min, max, step = 1, help }: { label: string; v: number; on: (v: number) => void; min?: number; max?: number; step?: number; help?: string }) {
  const [s, setS] = useState(String(v));
  useEffect(() => { setS(String(v)); }, [v]);
  return (
    <label className="text-xs text-nx-mute" title={help}>{label}
      <input inputMode="decimal" value={s} onChange={(e) => { setS(e.target.value); const n = Number(e.target.value.replace(",", ".")); if (!Number.isNaN(n) && e.target.value.trim() !== "" && (min === undefined || n >= min) && (max === undefined || n <= max)) on(n); }}
             aria-label={label} step={step} className={`${input} mt-1 block w-full text-right tabular-nums text-nx-ink`} />
    </label>
  );
}

function ListEditor<T extends Record<string, any>>({ title, rows, onChange, blank, fields }: { title: string; rows: T[]; onChange: (v: T[]) => void; blank: T; fields: [keyof T & string, string, "text" | "num"][] }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between"><span className="text-sm font-medium">{title}</span>
        <button className="text-xs text-nx-cyan hover:underline" onClick={() => onChange([...rows, { ...blank }])}>{tx("+ Ajouter")}</button></div>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-2 gap-2 rounded-lg border border-nx-line p-2">
          {fields.map(([k, l, kind]) => (
            <label key={k} className={`text-[11px] text-nx-mute ${kind === "text" ? "col-span-2" : ""}`}>{l}
              <input aria-label={`${title} ${i + 1} ${l}`} value={String(r[k])} inputMode={kind === "num" ? "decimal" : undefined}
                     onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, [k]: kind === "num" ? Number(e.target.value.replace(",", ".")) || 0 : e.target.value } : x)))}
                     className={`${input} mt-0.5 block w-full text-nx-ink ${kind === "num" ? "text-right tabular-nums" : ""}`} />
            </label>
          ))}
          <button className="col-span-2 text-right text-xs text-nx-mute hover:text-nx-hot" onClick={() => onChange(rows.filter((_, j) => j !== i))}>{tx("Retirer")}</button>
        </div>
      ))}
    </div>
  );
}

function niceStep(raw: number) {
  const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

function CashChart({ months }: { months: Month[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 900, H = 280, pad = { l: 70, r: 110, t: 14, b: 28 };
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const vals = months.flatMap((m) => [m.cum, m.cum_base, 0]);
  const lo0 = Math.min(...vals), hi0 = Math.max(...vals);
  const step = niceStep((hi0 - lo0) / 4 || 1);
  const lo = Math.floor(lo0 / step) * step, hi = Math.ceil(hi0 / step) * step || step;
  const ticks = Array.from({ length: Math.round((hi - lo) / step) + 1 }, (_, i) => lo + i * step);
  const x = (i: number) => pad.l + (months.length > 1 ? (i / (months.length - 1)) * iw : iw / 2);
  const y = (v: number) => pad.t + ih - ((v - lo) / (hi - lo || 1)) * ih;
  const path = (k: "cum" | "cum_base") => months.map((m, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(m[k]).toFixed(1)}`).join("");
  const last = months[months.length - 1];
  const hm = hover !== null ? months[hover] : null;
  return (
    <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">{tx("Trésorerie cumulée")}</h2>
        <div className="flex gap-4 text-xs text-nx-mute">
          <span className="flex items-center gap-1.5"><svg width="18" height="6" aria-hidden><line x1="0" y1="3" x2="18" y2="3" stroke={CYAN} strokeWidth="2" /></svg>{tx("Scénario")}</span>
          <span className="flex items-center gap-1.5"><svg width="18" height="6" aria-hidden><line x1="0" y1="3" x2="18" y2="3" stroke={MUTE} strokeWidth="2" strokeDasharray="4 3" /></svg>{tx("Tendance actuelle")}</span>
        </div>
      </div>
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={tx("Trésorerie cumulée du scénario et de la tendance actuelle")}
             onMouseLeave={() => setHover(null)}
             onMouseMove={(e) => { const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * W;
               setHover(Math.max(0, Math.min(months.length - 1, Math.round(((px - pad.l) / iw) * (months.length - 1))))); }}>
          {ticks.map((tv) => (
            <g key={tv}><line x1={pad.l} x2={W - pad.r} y1={y(tv)} y2={y(tv)} stroke={tv === 0 ? "#2a3f58" : "#1b2a3d"} strokeWidth={1} />
              <text x={pad.l - 8} y={y(tv) + 4} textAnchor="end" fontSize="11" fill={MUTE}>{htgk(tv).replace(" HTG", "")}</text></g>
          ))}
          {months.map((m, i) => (i % Math.ceil(months.length / 12) === 0 ? <text key={m.month} x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill={MUTE}>{m.label.split(" ")[0]}</text> : null))}
          <path d={path("cum_base")} fill="none" stroke={MUTE} strokeWidth={2} strokeDasharray="5 4" />
          <path d={path("cum")} fill="none" stroke={CYAN} strokeWidth={2} />
          <text x={x(months.length - 1) + 8} y={y(last.cum) + 4} fontSize="11" fill="#e8f4ff">{tx("Scénario")}</text>
          <text x={x(months.length - 1) + 8} y={y(last.cum_base) + (Math.abs(y(last.cum_base) - y(last.cum)) < 14 ? 18 : 4)} fontSize="11" fill={MUTE}>{tx("Tendance")}</text>
          {hm && hover !== null && <g><line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ih} stroke={MUTE} />
            <circle cx={x(hover)} cy={y(hm.cum)} r={4} fill={CYAN} stroke="#0a111c" strokeWidth={2} />
            <circle cx={x(hover)} cy={y(hm.cum_base)} r={4} fill={MUTE} stroke="#0a111c" strokeWidth={2} /></g>}
        </svg>
        {hm && hover !== null && (
          <div className="pointer-events-none absolute top-2 rounded-lg border border-nx-line bg-nx-bg/95 px-3 py-2 text-xs shadow-lg"
               style={{ left: `${(x(hover) / W) * 100}%`, transform: `translateX(${hover > months.length / 2 ? "-110%" : "10%"})` }}>
            <div className="text-nx-mute">{hm.label}</div>
            <div className="tabular-nums">{tx("Scénario :")} <b>{htg(hm.cum)}</b></div>
            <div className="tabular-nums text-nx-mute">{tx("Tendance :")} {htg(hm.cum_base)}</div>
            <div className="tabular-nums text-nx-mute">{tx("Résultat du mois :")} {htg(hm.result)}</div>
          </div>
        )}
      </div>
    </section>
  );
}

function Tornado({ rows }: { rows: Result["sensitivity"] }) {
  const max = Math.max(1, ...rows.flatMap((r) => [Math.abs(r.minus), Math.abs(r.plus)]));
  return (
    <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <h2 className="font-semibold">{tx("Sensibilité")}</h2>
      <p className="mb-3 text-xs text-nx-mute">{tx("Effet sur la trésorerie cumulée d'une variation de 10 points de chaque hypothèse, les autres restant fixes.")}</p>
      <div className="space-y-2">
        {rows.map((r) => {
          const neg = Math.min(r.minus, r.plus), pos = Math.max(r.minus, r.plus);
          return (
            <div key={r.lever} className="grid grid-cols-[130px_90px_1fr_90px] items-center gap-2 text-sm">
              <span>{r.label}</span>
              <span className="text-right text-xs tabular-nums text-nx-hot">{neg < 0 ? signed(neg) : ""}</span>
              <div className="relative h-4">
                <div className="absolute inset-y-0 left-1/2 w-px bg-nx-line" />
                {neg < 0 && <div className="absolute inset-y-0.5 right-1/2 rounded-sm bg-nx-hot/80" style={{ width: `${(-neg / max) * 50}%` }} />}
                {pos > 0 && <div className="absolute inset-y-0.5 left-1/2 rounded-sm bg-nx-cyan" style={{ width: `${(pos / max) * 50}%` }} />}
              </div>
              <span className="text-xs tabular-nums text-nx-ok">{pos > 0 ? signed(pos) : ""}</span>
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-nx-mute">{tx("Exemple : « Prix de vente » montre l'effet de")} {num(-10, 0)} {tx("et +10 points de prix.")}</p>
    </section>
  );
}
