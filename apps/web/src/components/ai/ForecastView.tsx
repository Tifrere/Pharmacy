"use client";
import { tx, locale } from "@/lib/i18n";
import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";

/* Onglet « Prévisions » de Pharmacy AI : liste des articles avec la prévision à 28 jours et sa fiabilité
   mesurée, puis le détail d'un article (90 jours d'historique + 28 jours prévus, intervalle à 80 %). */

type Row = {
  item_type: string; item_id: string; name: string; method: string; method_label: string; avg_daily: number;
  next_7: number; next_28: number; trend_pct: number | null; annual_factor: number; history_days: number;
  wape: number | null; naive_wape: number | null; reliability: string; stock: number; cover_days: number | null;
};
type ListOut = { horizon_days: number; items: Row[]; summary: { items: number; measured: number; better_than_naive: number; by_reliability: Record<string, number> } };
type Pt = { date: string; qty: number; lower?: number; upper?: number };
type Detail = { item: Row; history: Pt[]; forecast: Pt[]; today_qty: number; dow_factors: { day: string; factor: number }[] };

const CYAN = "#22e4ff";
const num = (v: number, d = 1) => new Intl.NumberFormat(locale(), { maximumFractionDigits: d }).format(v);
const pct = (v: number) => `${v > 0 ? "+" : ""}${num(v, 0)} %`;
const dShort = (s: string) => `${s.slice(8, 10)}/${s.slice(5, 7)}`;
const REL: Record<string, string> = {
  bonne: "border-nx-ok/40 text-nx-ok", moyenne: "border-nx-amber/50 text-nx-amber", faible: "border-nx-hot/50 text-nx-hot",
  "non mesurable": "border-nx-line text-nx-mute", "données insuffisantes": "border-nx-line text-nx-mute",
};
const REL_ICON: Record<string, string> = { bonne: "✓", moyenne: "●", faible: "▲", "non mesurable": "–", "données insuffisantes": "…" };

export default function ForecastView() {
  const [data, setData] = useState<ListOut | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<Row | null>(null);

  useEffect(() => {
    apiFetch<ListOut>("/api/v1/ai/forecast").then((d) => { setData(d); if (d.items[0]) setSel(d.items[0]); }).catch((e) => setErr(e?.message ?? tx("Erreur")));
  }, []);
  const rows = useMemo(() => (data?.items ?? []).filter((r) => r.name.toLowerCase().includes(q.toLowerCase())), [data, q]);

  if (err) return <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>;
  if (!data) return <p className="text-sm text-nx-mute">{tx("Calcul des prévisions…")}</p>;
  if (data.items.length === 0) return <p className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm text-nx-mute">{tx("Aucune vente sur les 15 derniers mois : pas de prévision possible.")}</p>;
  const s = data.summary;
  return (
    <div className="space-y-3">
      <p className="rounded-lg border border-nx-line bg-nx-panel px-4 py-2 text-xs text-nx-mute">
        {tx("Modèle statistique par article : tendance amortie sur les ventes hebdomadaires, profil des jours de la semaine, saison annuelle dès 13 mois d'historique, méthode de Croston pour les ventes rares. Fiabilité mesurée en prévoyant les 4 dernières semaines sans les voir :")} {s.measured} {tx("article(s) mesuré(s),")} {s.better_than_naive} {tx("mieux prévu(s) que la simple moyenne des 8 semaines.")}
      </p>
      {sel && <DetailPanel row={sel} />}
      <div className="flex items-center gap-3">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tx("Rechercher un article…")} aria-label={tx("Rechercher un article")}
               className="w-64 rounded border border-nx-line bg-nx-bg px-3 py-1.5 text-sm outline-none focus:border-nx-cyan" />
        <span className="text-xs text-nx-mute">{rows.length} {tx("article(s) · cliquez une ligne pour voir sa courbe")}</span>
      </div>
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
            <tr className="border-b border-nx-line">
              <th className="px-3 py-3">{tx("Article")}</th><th>{tx("Méthode")}</th><th className="text-right">{tx("Prévu/jour")}</th><th className="text-right">{tx("7 j")}</th>
              <th className="text-right">{tx("28 j")}</th><th className="text-right">{tx("Tendance")}</th><th className="text-right">{tx("Couverture")}</th>
              <th className="px-3">{tx("Fiabilité")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-nx-line">
            {rows.map((r) => (
              <tr key={r.item_id} onClick={() => setSel(r)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setSel(r)}
                  className={`cursor-pointer hover:bg-nx-cyan/5 ${sel?.item_id === r.item_id ? "bg-nx-cyan/10" : ""}`}>
                <td className="px-3 py-2 font-medium">{r.name}</td>
                <td className="text-xs text-nx-mute">{r.method_label}{r.annual_factor !== 1 && ` (×${num(r.annual_factor, 2)})`}</td>
                <td className="text-right tabular-nums">{num(r.avg_daily, 2)}</td>
                <td className="text-right tabular-nums">{num(r.next_7)}</td>
                <td className="text-right tabular-nums">{num(r.next_28)}</td>
                <td className={`text-right tabular-nums ${r.trend_pct !== null && r.trend_pct <= -20 ? "text-nx-amber" : ""}`}>{r.trend_pct === null ? "—" : pct(r.trend_pct)}</td>
                <td className={`text-right tabular-nums ${r.cover_days !== null && r.cover_days < 7 ? "text-nx-hot" : ""}`}>{r.cover_days === null ? "—" : `${num(r.cover_days)} j`}</td>
                <td className="px-3"><Reliability r={r} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Reliability({ r }: { r: Row }) {
  const tip = r.wape === null ? (r.history_days < 56 ? tx("{0} jour(s) d'historique, 56 nécessaires pour mesurer", r.history_days) : tx("pas de ventes sur la période de test"))
    : tx("Erreur {0} % sur 4 semaines (moyenne simple : {1})", num(r.wape * 100, 0), r.naive_wape === null ? "—" : num(r.naive_wape * 100, 0) + " %");
  return (
    <span title={tip} className={`inline-flex items-center gap-1 whitespace-nowrap rounded border px-2 py-0.5 text-[11px] ${REL[r.reliability]}`}>
      <span aria-hidden>{REL_ICON[r.reliability]}</span>{r.reliability}{r.wape !== null && ` · ${num(r.wape * 100, 0)} %`}
    </span>
  );
}

function DetailPanel({ row }: { row: Row }) {
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null);
    apiFetch<Detail>(`/api/v1/ai/forecast/${row.item_type}/${row.item_id}`).then(setD).catch((e) => setErr(e?.message ?? tx("Erreur")));
  }, [row.item_type, row.item_id]);
  return (
    <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold">{row.name}</h3>
        <div className="text-xs text-nx-mute">{row.method_label} · {num(row.next_28)} {tx("unités prévues sur 28 jours · stock")} {num(row.stock)}</div>
      </div>
      {err && <p className="text-sm text-nx-hot">{err}</p>}
      {!d && !err && <div className="h-[260px]" />}
      {d && <ForecastChart d={d} />}
      {d && (
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-nx-mute">
          <span className="flex items-center gap-1.5"><svg width="18" height="6" aria-hidden><line x1="0" y1="3" x2="18" y2="3" stroke={CYAN} strokeWidth="2" /></svg>{tx("Ventes réelles")}</span>
          <span className="flex items-center gap-1.5"><svg width="18" height="6" aria-hidden><line x1="0" y1="3" x2="18" y2="3" stroke={CYAN} strokeWidth="2" strokeDasharray="4 3" /></svg>{tx("Prévision")}</span>
          <span className="flex items-center gap-1.5"><span className="inline-block h-2.5 w-4 rounded-sm" style={{ background: `${CYAN}2e` }} aria-hidden />{tx("Intervalle à 80 %")}</span>
          <span className="ml-auto">{tx("Profil de la semaine :")}{" "}
            {d.dow_factors.map((f) => <span key={f.day} className="ml-2 tabular-nums" title={tx("{0} : {1} % d'un jour moyen", f.day, num(f.factor * 100, 0))}>{f.day.slice(0, 3)} {num(f.factor * 100, 0)} %</span>)}
          </span>
        </div>
      )}
    </section>
  );
}

function niceStep(raw: number) {
  const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

function ForecastChart({ d }: { d: Detail }) {
  const [hover, setHover] = useState<number | null>(null);
  const pts = [...d.history.map((p) => ({ ...p, kind: "hist" as const })), ...d.forecast.map((p) => ({ ...p, kind: "fc" as const }))];
  const W = 900, H = 260, pad = { l: 44, r: 12, t: 12, b: 26 };
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const rawMax = Math.max(1, ...pts.map((p) => Math.max(p.qty, p.upper ?? 0)));
  const step = niceStep(rawMax / 4);
  const max = Math.ceil(rawMax / step) * step;
  const ticks = Array.from({ length: Math.round(max / step) + 1 }, (_, i) => i * step);
  const x = (i: number) => pad.l + (i / (pts.length - 1)) * iw;
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  const nh = d.history.length;
  const path = (from: number, to: number, key: "qty" | "lower" | "upper") =>
    pts.slice(from, to).map((p, k) => `${k ? "L" : "M"}${x(from + k).toFixed(1)},${y((p as any)[key] ?? 0).toFixed(1)}`).join("");
  const band = `${path(nh, pts.length, "upper")}${pts.slice(nh).map((p, k) => `L${x(pts.length - 1 - k).toFixed(1)},${y(pts[pts.length - 1 - k].lower ?? 0).toFixed(1)}`).join("")}Z`;
  const hp = hover !== null ? pts[hover] : null;
  return (
    <div className="relative mt-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={tx("Ventes des 90 derniers jours et prévision à 28 jours pour {0}", d.item.name)}
           onMouseLeave={() => setHover(null)}
           onMouseMove={(e) => {
             const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
             const px = ((e.clientX - r.left) / r.width) * W;
             setHover(Math.max(0, Math.min(pts.length - 1, Math.round(((px - pad.l) / iw) * (pts.length - 1)))));
           }}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} stroke="#1b2a3d" strokeWidth={1} />
            <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="#8aa0b8">{num(t)}</text>
          </g>
        ))}
        {pts.map((p, i) => (p.date.endsWith("-01") ? (
          <text key={p.date} x={x(i)} y={H - 6} textAnchor="middle" fontSize="11" fill="#8aa0b8">{dShort(p.date)}</text>
        ) : null))}
        <path d={band} fill={`${CYAN}2e`} />
        <line x1={x(nh - 0.5)} x2={x(nh - 0.5)} y1={pad.t} y2={pad.t + ih} stroke="#8aa0b8" strokeDasharray="2 3" />
        <text x={x(nh - 0.5) + 4} y={pad.t + 10} fontSize="11" fill="#8aa0b8">{tx("prévision →")}</text>
        <path d={path(0, nh, "qty")} fill="none" stroke={CYAN} strokeWidth={2} strokeLinejoin="round" />
        <path d={path(nh - 1, pts.length, "qty")} fill="none" stroke={CYAN} strokeWidth={2} strokeDasharray="5 4" strokeLinejoin="round" />
        {hp && hover !== null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ih} stroke="#8aa0b8" strokeWidth={1} />
            <circle cx={x(hover)} cy={y(hp.qty)} r={4} fill={CYAN} stroke="#0a111c" strokeWidth={2} />
          </g>
        )}
      </svg>
      {hp && hover !== null && (
        <div className="pointer-events-none absolute top-2 rounded-lg border border-nx-line bg-nx-bg/95 px-3 py-2 text-xs shadow-lg"
             style={{ left: `${(x(hover) / W) * 100}%`, transform: `translateX(${hover > pts.length / 2 ? "-110%" : "10%"})` }}>
          <div className="text-nx-mute">{new Date(hp.date + "T12:00:00").toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long" })}</div>
          <div className="font-medium tabular-nums">{hp.kind === "hist" ? `${num(hp.qty)} vendu(s)` : tx("{0} prévu(s)", num(hp.qty, 2))}</div>
          {hp.kind === "fc" && <div className="tabular-nums text-nx-mute">entre {num(hp.lower ?? 0)} {tx("et")} {num(hp.upper ?? 0)}</div>}
        </div>
      )}
    </div>
  );
}
