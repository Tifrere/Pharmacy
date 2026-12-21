"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import AppShell from "@/components/AppShell";
import { AreaChart } from "@/components/dashboard/charts";
import { KpiCard, Panel, Seg } from "@/components/dashboard/widgets";
import { money, pct } from "@/lib/dashboard/format";
import { apiFetch } from "@/lib/api";

/* Finance : compte de résultat simplifié de la période (CA, coût des ventes,
   marge brute, dépenses, résultat), encaissements, sessions de caisse, dépenses. */

type Currency = "HTG" | "USD";
type Summary = {
  from: string; to: string; rate: { htg_per_usd: number };
  kpis: {
    revenue: number; taxes_collected: number; discounts: number; cost_of_goods: number;
    gross_margin: number; gross_margin_pct: number | null; expenses: number; net_result: number;
    purchases_received: number; insurance_receivable: number;
  };
  payments: { method: string; amount: number }[];
  expenses_by_category: { category: string; amount: number; count: number }[];
  cash_sessions: { open: number; closed: number; total_difference: number };
  daily: { date: string; revenue: number; gross_margin: number; expenses: number }[];
};
type Session = {
  id: string; register_name: string | null; opened_by_name: string | null; status: string;
  opened_at: string; closed_at: string | null; opening_float: number;
  expected_cash: number | null; counted_cash: number | null; difference: number | null; notes: string | null;
  summary: { sales_total: number; sales_count: number; expected_cash: number } | null;
};
type Expense = {
  id: string; expense_date: string; category: string; description: string; amount: number;
  payment_method: string; cash_session_id: string | null; reference: string | null;
};

const CATEGORY: Record<string, string> = {
  personnel: "Personnel", location: "Location", energie: "Énergie (EDH, carburant)", telecom: "Télécommunications",
  transport: "Transport", maintenance: "Maintenance", administration: "Administration", securite: "Sécurité",
  marketing: "Marketing", services_pro: "Services professionnels", taxes: "Taxes et redevances",
  services_financiers: "Services financiers", assurances: "Assurances", numerique: "Services numériques", autre: "Autres",
};
/* Anciens codes (dépenses saisies avant le module Dépenses & charges) */
const OLD_CATEGORY: Record<string, string> = {
  loyer: "Location", salaires: "Personnel", electricite: "Énergie", carburant: "Énergie", fournitures: "Administration",
  entretien: "Maintenance", banque: "Services financiers",
};
const catLabel = (c: string) => CATEGORY[c] ?? OLD_CATEGORY[c] ?? c;
const METHOD: Record<string, string> = {
  cash: "Espèces", mobile: "MonCash / NatCash", card: "Carte", bank: "Banque",
  insurance: "Assurance (à recevoir)", dispensing_patient: "Part patient (ordonnances)",
};

function localToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Port-au-Prince" }).format(new Date());
}
function shift(iso: string, days: number) {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}
function periodRange(p: string): [string, string] {
  const today = localToday();
  if (p === "7") return [shift(today, -6), today];
  if (p === "month") return [`${today.slice(0, 7)}-01`, today];
  if (p === "prev") {
    const first = new Date(`${today.slice(0, 7)}-01T12:00:00`);
    first.setMonth(first.getMonth() - 1);
    const f = first.toISOString().slice(0, 10);
    const lastDay = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
    return [f, `${f.slice(0, 7)}-${String(lastDay).padStart(2, "0")}`];
  }
  return [shift(today, -29), today];
}
const fmtDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("fr-FR", { day: "2-digit", month: "short" });
const fmtDT = (iso: string) => new Date(iso).toLocaleString("fr-FR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

export default function FinancePage() {
  const [period, setPeriod] = useState("30");
  const [cur, setCur] = useState<Currency>("HTG");
  const [data, setData] = useState<Summary | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [expenses, setExpenses] = useState<Expense[]>([]);
  const [openSessions, setOpenSessions] = useState<Session[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [from, to] = useMemo(() => periodRange(period), [period]);

  const load = useCallback(async () => {
    try {
      const [s, sess, exp, cur] = await Promise.all([
        apiFetch<Summary>(`/api/v1/finance/summary?from=${from}&to=${to}`),
        apiFetch<{ items: Session[] }>("/api/v1/cash/sessions?size=10"),
        apiFetch<{ items: Expense[] }>(`/api/v1/finance/expenses?from=${from}&to=${to}&size=50`),
        apiFetch<Session[]>("/api/v1/cash/sessions/current"),
      ]);
      setData(s); setSessions(sess.items); setExpenses(exp.items); setOpenSessions(cur); setErr(null);
    } catch (e: any) {
      setErr(e?.message ?? "Erreur");
    }
  }, [from, to]);
  useEffect(() => { load(); }, [load]);

  const rate = data?.rate.htg_per_usd ?? 131;
  const fmt = (v: number, compact = false) => money(v, cur, rate, compact);
  const k = data?.kpis;

  async function removeExpense(e: Expense) {
    try {
      await apiFetch(`/api/v1/finance/expenses/${e.id}`, { method: "DELETE" });
      await load();
    } catch (x: any) { setErr(x?.message ?? "Erreur"); }
  }

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">Caisse &amp; Finance</div>
            <h1 className="text-3xl font-semibold tracking-tight">Finance</h1>
            <p className="text-sm text-nx-mute">Du {fmtDay(from)} au {fmtDay(to)} · heure d&apos;Haïti</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Seg label="Période" value={period} onChange={setPeriod}
                 options={[{ value: "7", label: "7 j" }, { value: "30", label: "30 j" }, { value: "month", label: "Ce mois" }, { value: "prev", label: "Mois dernier" }]} />
            <Seg label="Devise" value={cur} onChange={setCur} options={[{ value: "HTG", label: "HTG" }, { value: "USD", label: "USD" }]} />
          </div>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}

        {k && data && (
          <>
            <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
              <KpiCard label="Chiffre d'affaires" value={fmt(k.revenue, true)}
                       sub={`dont TCA ${fmt(k.taxes_collected, true)}${k.discounts ? ` · remises ${fmt(k.discounts, true)}` : ""}`}
                       spark={data.daily.map((d) => d.revenue)} />
              <KpiCard label="Coût des ventes" value={fmt(k.cost_of_goods, true)} sub="coût d'achat des lots vendus" />
              <KpiCard label="Marge brute" value={fmt(k.gross_margin, true)} sub={`${pct(k.gross_margin_pct)} du CA hors taxes`}
                       spark={data.daily.map((d) => d.gross_margin)} />
              <KpiCard label="Dépenses" value={fmt(k.expenses, true)} sub={`${data.expenses_by_category.reduce((s, c) => s + c.count, 0)} dépense(s)`} />
              <KpiCard label="Résultat net" value={fmt(k.net_result, true)} tone={k.net_result < 0 ? "hot" : "cyan"}
                       sub="marge brute − dépenses" />
            </section>

            <div className="grid gap-5 xl:grid-cols-3">
              <Panel title="Chiffre d'affaires par jour" className="xl:col-span-2">
                <AreaChart ariaLabel="Chiffre d'affaires par jour" format={(v) => fmt(v, true)}
                           points={data.daily.map((d) => ({
                             label: fmtDay(d.date), value: cur === "HTG" ? d.revenue : d.revenue / rate,
                             detail: `marge ${fmt(d.gross_margin, true)} · dépenses ${fmt(d.expenses, true)}`,
                           }))} height={260} />
              </Panel>
              <div className="space-y-5">
                <Panel title="Trésorerie à suivre">
                  <dl className="space-y-2 text-sm">
                    <Line k="Achats reçus (fournisseurs)" v={fmt(k.purchases_received)} />
                    <Line k="Assurances à recevoir" v={fmt(k.insurance_receivable)} />
                    <Line k="Caisses ouvertes" v={String(openSessions.length)} />
                    <Line k="Écarts de caisse (période)" v={fmt(data.cash_sessions.total_difference)}
                          tone={data.cash_sessions.total_difference < 0 ? "hot" : undefined} />
                  </dl>
                </Panel>
                <Bars title="Encaissements par mode" rows={data.payments.map((p) => ({ label: METHOD[p.method] ?? p.method, amount: p.amount }))} fmt={fmt} />
              </div>
            </div>

            <div className="grid gap-5 xl:grid-cols-2">
              <Bars title="Dépenses par catégorie" tone="amber"
                    rows={data.expenses_by_category.map((c) => ({ label: catLabel(c.category), amount: c.amount }))} fmt={fmt} />

              <Panel title="Sessions de caisse récentes">
                {sessions.length === 0 ? <p className="text-sm text-nx-mute">Aucune session.</p> : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead className="text-left text-[10px] uppercase tracking-[0.14em] text-nx-mute">
                        <tr><th className="pb-2 font-medium">Caisse</th><th className="pb-2 font-medium">Ouverture</th>
                          <th className="pb-2 text-right font-medium">Ventes</th><th className="pb-2 text-right font-medium">Attendu</th>
                          <th className="pb-2 text-right font-medium">Écart</th></tr>
                      </thead>
                      <tbody className="divide-y divide-nx-line/60">
                        {sessions.map((s) => (
                          <tr key={s.id} title={s.notes ?? undefined}>
                            <td className="py-2">{s.register_name}<div className="text-xs text-nx-mute">{s.opened_by_name}</div></td>
                            <td className="whitespace-nowrap py-2">{fmtDT(s.opened_at)}
                              <div className="text-xs text-nx-mute">{s.closed_at ? `clôturée ${fmtDT(s.closed_at)}` : <span className="text-nx-ok">ouverte</span>}</div></td>
                            <td className="whitespace-nowrap py-2 pl-3 text-right tabular-nums">{fmt(s.summary?.sales_total ?? 0)}</td>
                            <td className="whitespace-nowrap py-2 pl-3 text-right tabular-nums">{fmt(s.expected_cash ?? s.summary?.expected_cash ?? 0)}</td>
                            <td className={`whitespace-nowrap py-2 pl-3 text-right tabular-nums ${s.difference == null ? "text-nx-mute" : s.difference === 0 ? "text-nx-ok" : s.difference < 0 ? "text-nx-hot" : "text-nx-amber"}`}>
                              {s.difference == null ? "—" : `${s.difference > 0 ? "+" : ""}${fmt(s.difference)}`}
                              {s.notes && <div className="max-w-[14rem] truncate text-xs text-nx-mute">{s.notes}</div>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Panel>
            </div>

            <Panel title="Dépenses de la période"
                   right={<span className="flex items-center gap-2"><a href="/depenses" className="text-xs text-nx-cyan hover:underline">Module Dépenses &amp; charges →</a><button onClick={() => setShowForm((v) => !v)} className="rounded-lg bg-nx-cyan px-3 py-1.5 text-xs font-semibold text-nx-bg hover:shadow-glow">
                     {showForm ? "Fermer" : "Saisie rapide"}</button></span>}>
              {showForm && <ExpenseForm openSessions={openSessions} onSaved={async () => { setShowForm(false); await load(); }} />}
              {expenses.length === 0 ? <p className="text-sm text-nx-mute">Aucune dépense sur la période.</p> : (
                <table className="w-full text-sm">
                  <thead className="text-left text-[10px] uppercase tracking-[0.14em] text-nx-mute">
                    <tr><th className="pb-2 font-medium">Date</th><th className="pb-2 font-medium">Catégorie</th>
                      <th className="pb-2 font-medium">Description</th><th className="pb-2 font-medium">Paiement</th>
                      <th className="pb-2 text-right font-medium">Montant</th><th /></tr>
                  </thead>
                  <tbody className="divide-y divide-nx-line/60">
                    {expenses.map((e) => (
                      <tr key={e.id}>
                        <td className="whitespace-nowrap py-2">{fmtDay(e.expense_date)}</td>
                        <td className="py-2">{catLabel(e.category)}</td>
                        <td className="py-2">{e.description}{e.reference && <span className="text-xs text-nx-mute"> · {e.reference}</span>}</td>
                        <td className="py-2">{METHOD[e.payment_method] ?? e.payment_method}{e.cash_session_id && <span className="block text-xs text-nx-mute">sortie de caisse</span>}</td>
                        <td className="py-2 text-right tabular-nums">{fmt(e.amount)}</td>
                        <td className="py-2 text-right">
                          <button onClick={() => removeExpense(e)} className="text-xs text-nx-mute hover:text-nx-hot">Supprimer</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>
          </>
        )}
      </div>
    </AppShell>
  );
}

function Line({ k, v, tone }: { k: string; v: string; tone?: "hot" }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-nx-mute">{k}</dt>
      <dd className={`tabular-nums ${tone === "hot" ? "text-nx-hot" : ""}`}>{v}</dd>
    </div>
  );
}

function Bars({ title, rows, fmt, tone = "cyan" }: {
  title: string; rows: { label: string; amount: number }[]; fmt: (v: number) => string; tone?: "cyan" | "amber";
}) {
  const total = rows.reduce((s, r) => s + r.amount, 0) || 1;
  return (
    <Panel title={title}>
      {rows.length === 0 ? <p className="text-sm text-nx-mute">Rien sur la période.</p> : (
        <ul className="space-y-3">
          {rows.map((r) => (
            <li key={r.label} className="text-sm">
              <div className="flex justify-between gap-2">
                <span>{r.label}</span>
                <span className="tabular-nums text-nx-mute">{pct((r.amount / total) * 100)} · <span className="text-nx-ink">{fmt(r.amount)}</span></span>
              </div>
              <div className="mt-1 h-1.5 rounded-full bg-nx-line">
                <div className={`h-1.5 rounded-full ${tone === "amber" ? "bg-nx-amber" : "bg-nx-cyan"}`} style={{ width: `${(r.amount / total) * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function ExpenseForm({ openSessions, onSaved }: { openSessions: Session[]; onSaved: () => void }) {
  const [f, setF] = useState({
    expense_date: localToday(), category: "energie", description: "", amount: "",
    payment_method: "cash", cash_session_id: "", reference: "", warehouse_id: "",
  });
  const [err, setErr] = useState<string | null>(null);
  const [sites, setSites] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    apiFetch<any>("/api/v1/warehouses?size=200").then((r) => setSites((Array.isArray(r) ? r : r.items ?? []).filter((w: any) => w.is_active !== false))).catch(() => {});
  }, []);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  async function save() {
    setErr(null);
    try {
      await apiFetch("/api/v1/finance/expenses", {
        method: "POST",
        body: JSON.stringify({
          ...f, amount: Number(f.amount.replace(",", ".")),
          cash_session_id: f.payment_method === "cash" && f.cash_session_id ? f.cash_session_id : null,
          reference: f.reference || null, warehouse_id: f.warehouse_id || null,
        }),
      });
      onSaved();
    } catch (e: any) { setErr(e?.message ?? "Erreur"); }
  }
  const input = "mt-1 w-full rounded-lg border px-3 py-2";
  return (
    <div className="mb-5 grid gap-3 rounded-lg border border-nx-line bg-nx-panel2 p-4 text-sm md:grid-cols-3">
      <label><span className="text-nx-mute">Date</span><input type="date" value={f.expense_date} onChange={set("expense_date")} className={input} /></label>
      <label><span className="text-nx-mute">Catégorie</span>
        <select value={f.category} onChange={set("category")} className={input}>
          {Object.entries(CATEGORY).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select></label>
      <label><span className="text-nx-mute">Montant (HTG)</span><input inputMode="decimal" value={f.amount} onChange={set("amount")} className={input} /></label>
      <label className="md:col-span-2"><span className="text-nx-mute">Description</span>
        <input value={f.description} onChange={set("description")} placeholder="ex. Gazoline pour la génératrice" className={input} /></label>
      <label><span className="text-nx-mute">Payée par</span>
        <select value={f.payment_method} onChange={set("payment_method")} className={input}>
          <option value="cash">Espèces</option><option value="bank">Banque / chèque</option><option value="mobile">MonCash / NatCash</option>
        </select></label>
      {f.payment_method === "cash" && (
        <label className="md:col-span-2"><span className="text-nx-mute">Sortie de la caisse</span>
          <select value={f.cash_session_id} onChange={set("cash_session_id")} className={input}>
            <option value="">Non : payée hors caisse (coffre, caisse de l&apos;admin…)</option>
            {openSessions.map((s) => <option key={s.id} value={s.id}>{s.register_name} · {s.opened_by_name}</option>)}
          </select></label>
      )}
      {sites.length > 1 && (
        <label><span className="text-nx-mute">Site concerné</span>
          <select value={f.warehouse_id} onChange={set("warehouse_id")} className={input}>
            <option value="">Charge commune (répartie entre les sites)</option>
            {sites.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select></label>
      )}
      <label><span className="text-nx-mute">Référence (facture, reçu)</span><input value={f.reference} onChange={set("reference")} className={input} /></label>
      {err && <p className="text-nx-hot md:col-span-3">{err}</p>}
      <div className="md:col-span-3">
        <button onClick={save} disabled={!(Number(f.amount.replace(",", ".")) > 0) || f.description.trim().length < 2}
                className="rounded-lg bg-nx-cyan px-4 py-2 font-semibold text-nx-bg disabled:opacity-40">Enregistrer la dépense</button>
      </div>
    </div>
  );
}
