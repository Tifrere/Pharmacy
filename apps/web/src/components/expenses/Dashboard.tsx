"use client";
import { tx } from "@/lib/i18n";
/* Tableau de bord des dépenses : indicateurs, répartition, évolution mensuelle et budget, échéances, copilote. */
import { useState } from "react";
import { Notice, Pill, Tile } from "@/components/intel/ui";
import { MONTHS, dfr, htg, kG, pct } from "./common";

export type Dash = {
  year: number; month: number; label: string;
  kpis: { total: number; paid: number; unpaid: number; budget: number; fixed: number; variable: number;
          execution_pct: number | null; pending_approval: number; drafts: number };
  by_category: { category: string; label: string; amount: number; budget: number; pct_budget: number | null }[];
  monthly: { month: string; actual: number; budget: number }[];
  outflows: { method: string; label: string; amount: number }[];
  due: { id: string; number: string; due_date: string | null; description: string; category_label: string;
         amount: number; remaining: number; status: string; overdue: boolean }[];
  due_total: number;
  pnl: { revenue: number; cost_of_goods: number; gross_margin: number; gross_margin_pct: number | null;
         operating_expenses: number; operating_result: number; operating_margin_pct: number | null;
         break_even_revenue: number | null; purchases_received: number; note: string };
  insights: { kind: string; tone: string; title: string; text: string }[];
  anomalies: { code: string; severity: string; expense_id: string; title: string; detail: string }[];
};

const CYAN = "#22d3ee";

/** Répartition par catégorie : barres classées, repère du budget, dépassement signalé en texte. */
function CategoryBars({ rows }: { rows: Dash["by_category"] }) {
  const max = Math.max(1, ...rows.map((r) => Math.max(r.amount, r.budget)));
  if (!rows.length) return <p className="text-sm text-nx-mute">{tx("Aucune dépense ce mois-ci.")}</p>;
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => {
        const over = r.budget > 0 && r.amount > r.budget;
        return (
          <li key={r.category} title={`${r.label} : ${htg(r.amount)}${r.budget ? tx(" sur {0} budgétés", htg(r.budget)) : tx(" (pas de budget)")}`}>
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="truncate">{r.label}</span>
              <span className="whitespace-nowrap tabular-nums">
                {htg(r.amount)}
                {r.budget > 0 ? (
                  <span className={`ml-2 text-xs ${over ? "text-nx-hot" : "text-nx-mute"}`}>
                    {over ? tx("▲ {0} du budget", pct(r.pct_budget)) : pct(r.pct_budget)}
                  </span>
                ) : <span className="ml-2 text-xs text-nx-mute">{tx("sans budget")}</span>}
              </span>
            </div>
            <div className="relative mt-1 h-2 rounded bg-nx-line/40">
              <div className="h-2 rounded" style={{ width: `${(r.amount / max) * 100}%`, background: over ? "#f87171" : CYAN }} />
              {r.budget > 0 && (
                <div className="absolute -top-1 h-4 w-0.5 bg-nx-ink/80" style={{ left: `calc(${(r.budget / max) * 100}% - 1px)` }} aria-hidden />
              )}
            </div>
          </li>
        );
      })}
      <li className="flex items-center gap-4 pt-1 text-[11px] text-nx-mute">
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded" style={{ background: CYAN }} />{tx("Réalisé")}</span>
        <span className="flex items-center gap-1"><span className="inline-block h-3 w-0.5 bg-nx-ink/80" />{tx("Budget")}</span>
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded" style={{ background: "#f87171" }} />{tx("Dépassement")}</span>
      </li>
    </ul>
  );
}

/** Évolution mensuelle : barres du réalisé et ligne pointillée du budget, sur un seul axe. */
function MonthlyChart({ rows }: { rows: Dash["monthly"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 640, H = 220, L = 48, B = 26, T = 10;
  const max = Math.max(1, ...rows.map((r) => Math.max(r.actual, r.budget))) * 1.1;
  const step = (W - L - 8) / Math.max(1, rows.length);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * max);
  const hasBudget = rows.some((r) => r.budget > 0);
  const pts = rows.map((r, i) => `${L + step * i + step / 2},${y(r.budget)}`).join(" ");
  const h = hover !== null ? rows[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={tx("Dépenses mensuelles et budget sur 12 mois")}
           onMouseLeave={() => setHover(null)}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={L} x2={W - 8} y1={y(t)} y2={y(t)} stroke="currentColor" className="text-nx-line" strokeOpacity={0.6} />
            <text x={L - 6} y={y(t) + 4} textAnchor="end" fontSize={10} className="fill-nx-mute">{kG(t)}</text>
          </g>
        ))}
        {rows.map((r, i) => {
          const x = L + step * i;
          const bw = Math.min(28, step - 8);
          const top = y(r.actual);
          return (
            <g key={r.month} onMouseEnter={() => setHover(i)}>
              <rect x={x} y={T} width={step} height={H - T - B} fill="transparent" />
              {r.actual > 0 && (
                <path d={`M${x + (step - bw) / 2},${H - B} V${top + 4} q0,-4 4,-4 h${bw - 8} q4,0 4,4 V${H - B} Z`}
                      fill={CYAN} opacity={hover === null || hover === i ? 1 : 0.45} />
              )}
              <text x={x + step / 2} y={H - 8} textAnchor="middle" fontSize={10} className="fill-nx-mute">
                {MONTHS[Number(r.month.slice(5, 7)) - 1]}
              </text>
            </g>
          );
        })}
        {hasBudget && <polyline points={pts} fill="none" stroke="#94a3b8" strokeWidth={2} strokeDasharray="5 4" pointerEvents="none" />}
        {hover !== null && <line x1={L + step * hover + step / 2} x2={L + step * hover + step / 2} y1={T} y2={H - B}
                                 stroke="#94a3b8" strokeOpacity={0.4} pointerEvents="none" />}
      </svg>
      {h && hover !== null && (
        <div className="pointer-events-none absolute top-2 rounded border border-nx-line bg-nx-bg/95 px-3 py-2 text-xs shadow"
             style={{ left: `${Math.min(70, ((L + step * hover) / W) * 100)}%` }}>
          <div className="font-medium">{MONTHS[Number(h.month.slice(5, 7)) - 1]} {h.month.slice(0, 4)}</div>
          <div className="tabular-nums">{tx("Réalisé :")} {htg(h.actual)}</div>
          <div className="tabular-nums text-nx-mute">{tx("Budget :")} {h.budget ? htg(h.budget) : "—"}</div>
          {h.budget > 0 && <div className="tabular-nums text-nx-mute">{tx("Écart :")} {htg(h.actual - h.budget)}</div>}
        </div>
      )}
      <div className="mt-1 flex gap-4 text-[11px] text-nx-mute">
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-4 rounded" style={{ background: CYAN }} />{tx("Dépenses")}</span>
        {hasBudget && <span className="flex items-center gap-1"><svg width="18" height="4"><line x1="0" x2="18" y1="2" y2="2" stroke="#94a3b8" strokeWidth="2" strokeDasharray="5 4" /></svg>{tx("Budget")}</span>}
      </div>
    </div>
  );
}

function Meter({ value, alertPct }: { value: number | null; alertPct: number }) {
  const v = value ?? 0;
  const tone = v >= 100 ? "text-nx-hot" : v >= alertPct ? "text-nx-amber" : "text-nx-ok";
  const bar = v >= 100 ? "#f87171" : v >= alertPct ? "#fbbf24" : "#34d399";
  return (
    <div>
      <div className={`text-4xl font-semibold tabular-nums ${tone}`}>{value == null ? "—" : pct(value)}</div>
      <div className="mt-1 text-xs text-nx-mute">
        {value == null ? tx("Aucun budget pour ce mois") : v >= 100 ? tx("Budget dépassé") : v >= alertPct ? tx("Seuil d'alerte ({0} %) atteint", alertPct) : tx("Dans le budget")}
      </div>
      <div className="relative mt-3 h-3 rounded bg-nx-line/40">
        <div className="h-3 rounded" style={{ width: `${Math.min(100, v)}%`, background: bar }} />
        <div className="absolute -top-1 h-5 w-0.5 bg-nx-ink/70" style={{ left: `${alertPct}%` }} title={tx("Seuil d'alerte {0} %", alertPct)} />
      </div>
    </div>
  );
}

const Card = ({ title, children, right }: { title: string; children: React.ReactNode; right?: React.ReactNode }) => (
  <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
    <div className="mb-3 flex items-center justify-between gap-2">
      <h2 className="text-sm font-semibold uppercase tracking-wide text-nx-mute">{title}</h2>{right}
    </div>
    {children}
  </section>
);

export default function Dashboard({ d, alertPct, onOpen, onTab }: {
  d: Dash; alertPct: number; onOpen: (id: string) => void; onTab: (t: string) => void;
}) {
  const k = d.kpis;
  const p = d.pnl;
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
        <Tile label={tx("Total du mois")} value={htg(k.total)} sub={tx("{0} à valider · {1} brouillon(s)", k.pending_approval, k.drafts)} />
        <Tile label={tx("Payées")} value={htg(k.paid)} tone="ok" />
        <Tile label={tx("Impayées")} value={htg(k.unpaid)} tone={k.unpaid > 0 ? "amber" : undefined} />
        <Tile label={tx("Budget mensuel")} value={k.budget ? htg(k.budget) : "—"} />
        <Tile label={tx("Charges fixes")} value={htg(k.fixed)} sub={k.total ? pct((k.fixed / k.total) * 100) : undefined} />
        <Tile label={tx("Charges variables")} value={htg(k.variable)} sub={k.total ? pct((k.variable / k.total) * 100) : undefined} />
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2"><Card title={tx("Évolution mensuelle et budget")}><MonthlyChart rows={d.monthly} /></Card></div>
        <Card title={tx("Exécution budgétaire")}>
          <Meter value={k.execution_pct} alertPct={alertPct} />
          <div className="mt-4 space-y-1 text-sm">
            <div className="flex justify-between"><span className="text-nx-mute">{tx("Réalisé")}</span><span className="tabular-nums">{htg(k.total)}</span></div>
            <div className="flex justify-between"><span className="text-nx-mute">{tx("Budget")}</span><span className="tabular-nums">{k.budget ? htg(k.budget) : "—"}</span></div>
            {k.budget > 0 && <div className="flex justify-between"><span className="text-nx-mute">{tx("Reste")}</span><span className="tabular-nums">{htg(k.budget - k.total)}</span></div>}
          </div>
          <div className="mt-4 border-t border-nx-line pt-3">
            <div className="mb-1 text-xs text-nx-mute">{tx("Sorties de trésorerie du mois")}</div>
            {d.outflows.length ? d.outflows.map((o) => (
              <div key={o.method} className="flex justify-between text-sm"><span>{o.label}</span><span className="tabular-nums">{htg(o.amount)}</span></div>
            )) : <div className="text-sm text-nx-mute">{tx("Aucun paiement.")}</div>}
          </div>
        </Card>
      </div>

      <div className="grid gap-5 xl:grid-cols-2">
        <Card title={tx("Répartition par catégorie")}><CategoryBars rows={d.by_category} /></Card>
        <Card title={tx("Copilote dépenses")}>
          <ul className="space-y-3">
            {d.insights.map((i, n) => (
              <li key={n} className="rounded-lg border border-nx-line bg-nx-bg/40 p-3">
                <div className={`text-sm font-medium ${i.tone === "hot" ? "text-nx-hot" : i.tone === "warn" ? "text-nx-amber" : i.tone === "ok" ? "text-nx-ok" : "text-nx-cyan"}`}>
                  {i.tone === "hot" ? "⚠ " : "✦ "}{i.title}
                </div>
                <p className="mt-0.5 text-sm text-nx-ink/90">{i.text}</p>
              </li>
            ))}
            {!d.insights.length && <li className="text-sm text-nx-mute">{tx("Pas d'observation particulière ce mois-ci.")}</li>}
          </ul>
          <p className="mt-3 text-[11px] text-nx-mute">{tx("Observations calculées sur vos données. Elles ne déclenchent aucune action seules.")}</p>
        </Card>
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <Card title={tx("Échéances")} right={<button className="text-xs text-nx-cyan hover:underline" onClick={() => onTab("due")}>{tx("Tout voir")}</button>}>
          <div className="mb-2 text-sm">{tx("À payer d'ici 7 jours :")} <b className="tabular-nums">{htg(d.due_total)}</b></div>
          <ul className="divide-y divide-nx-line/60">
            {d.due.slice(0, 6).map((e) => (
              <li key={e.id}>
                <button className="flex w-full items-center justify-between gap-2 py-2 text-left text-sm hover:text-nx-cyan" onClick={() => onOpen(e.id)}>
                  <span className="min-w-0">
                    <span className="block truncate">{e.description}</span>
                    <span className={`text-xs ${e.overdue ? "text-nx-hot" : "text-nx-mute"}`}>{e.overdue ? tx("En retard · ") : ""}{dfr(e.due_date)}</span>
                  </span>
                  <span className="whitespace-nowrap tabular-nums">{htg(e.remaining)}</span>
                </button>
              </li>
            ))}
            {!d.due.length && <li className="py-2 text-sm text-nx-mute">{tx("Rien à payer.")}</li>}
          </ul>
        </Card>
        <Card title={tx("Dépenses à vérifier")}>
          <ul className="space-y-2">
            {d.anomalies.map((a, n) => (
              <li key={n}>
                <button className="w-full text-left text-sm hover:text-nx-cyan" onClick={() => onOpen(a.expense_id)}>
                  <Pill cls={a.severity === "warning" ? "border-nx-amber/60 text-nx-amber" : "border-nx-line text-nx-mute"}>
                    {a.severity === "warning" ? tx("À vérifier") : tx("Info")}
                  </Pill>{" "}
                  {a.title}
                  <span className="block text-xs text-nx-mute">{a.detail}</span>
                </button>
              </li>
            ))}
            {!d.anomalies.length && <li className="text-sm text-nx-mute">{tx("Aucune anomalie détectée.")}</li>}
          </ul>
        </Card>
        <Card title={tx("Compte de résultat simplifié")}>
          <table className="w-full text-sm">
            <tbody className="tabular-nums">
              <tr><td className="py-0.5">{tx("Chiffre d'affaires net")}</td><td className="text-right">{htg(p.revenue)}</td></tr>
              <tr><td className="py-0.5 text-nx-mute">{tx("− Coût des marchandises vendues")}</td><td className="text-right text-nx-mute">{htg(p.cost_of_goods)}</td></tr>
              <tr className="font-semibold"><td className="py-0.5">{tx("= Marge brute")}</td><td className="text-right">{htg(p.gross_margin)}</td></tr>
              <tr><td className="py-0.5 text-nx-mute">{tx("− Charges d'exploitation")}</td><td className="text-right text-nx-mute">{htg(p.operating_expenses)}</td></tr>
              <tr className={`border-t border-nx-line font-semibold ${p.operating_result < 0 ? "text-nx-hot" : "text-nx-ok"}`}>
                <td className="py-1">{tx("= Résultat d'exploitation")}</td><td className="text-right">{htg(p.operating_result)}</td></tr>
              <tr><td className="py-0.5 text-xs text-nx-mute">{tx("Taux de marge brute")}</td><td className="text-right text-xs">{pct(p.gross_margin_pct)}</td></tr>
              <tr><td className="py-0.5 text-xs text-nx-mute">{tx("Taux de marge d'exploitation")}</td><td className="text-right text-xs">{pct(p.operating_margin_pct)}</td></tr>
              {p.break_even_revenue != null && <tr><td className="py-0.5 text-xs text-nx-mute">{tx("Seuil de rentabilité (CA)")}</td><td className="text-right text-xs">{htg(p.break_even_revenue)}</td></tr>}
            </tbody>
          </table>
          <Notice>{p.note}</Notice>
        </Card>
      </div>
    </div>
  );
}
