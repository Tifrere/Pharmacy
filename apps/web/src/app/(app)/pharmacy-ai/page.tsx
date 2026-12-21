"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import ForecastView from "@/components/ai/ForecastView";

/* Pharmacy AI : suggestions de réapprovisionnement, lots à risque de péremption, anomalies,
   et copilote de gestion. Tout est suggestion : l'équipe décide et agit. */

type Reorder = {
  item_type: string; item_id: string; name: string; regulated: boolean; daily_demand: number; stock: number; on_order: number;
  cover_days: number; lead_time_days: number; suggested_qty: number; unit_cost: number | null; est_cost: number | null;
  supplier_id: string | null; supplier_name: string | null; urgency: "rupture" | "critique" | "a_prevoir"; low_data: boolean; reason: string;
};
type Expiry = { batch_id: string; lot_number: string; name: string; expiry_date: string; days_left: number; quantity: number; at_risk_qty: number; at_risk_value: number | null; daily_demand: number; expired: boolean; suggestion: string };
type Anomaly = { code: string; severity: "critical" | "serious" | "warning"; title: string; detail: string; items: { label: string }[] };
type Summary = { generated_at: string; reorder: Reorder[]; expiry: Expiry[]; anomalies: Anomaly[]; totals: { stockouts: number; critical: number; reorder_cost: number; expiry_value: number; anomalies: number } };
type Msg = { role: "user" | "assistant"; content: string; tools?: string[] };

const htg = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${new Intl.NumberFormat(locale(), { maximumFractionDigits: 0 }).format(v)} HTG`);
const num = (v: number) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 1 }).format(v);
const URG: Record<string, { label: string; icon: string; cls: string }> = {
  rupture: { label: tx("Rupture"), icon: "⛔", cls: "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" },
  critique: { label: tx("Critique"), icon: "▲", cls: "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" },
  a_prevoir: { label: tx("À prévoir"), icon: "●", cls: "border-nx-line text-nx-mute" },
};
const SEV: Record<string, { label: string; icon: string; cls: string }> = {
  critical: { label: tx("Critique"), icon: "⛔", cls: "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" },
  serious: { label: tx("Important"), icon: "▲", cls: "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" },
  warning: { label: tx("À surveiller"), icon: "●", cls: "border-nx-line text-nx-mute" },
};
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";

export default function PharmacyAiPage() {
  const [data, setData] = useState<Summary | null>(null);
  const [engine, setEngine] = useState<{ engine: string; model: string | null } | null>(null);
  const [tab, setTab] = useState<"reorder" | "forecast" | "expiry" | "anomalies">("reorder");
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<React.ReactNode>(null);

  const load = useCallback(async () => {
    try { setData(await apiFetch<Summary>("/api/v1/ai/insights")); setErr(null); } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, []);
  useEffect(() => { load(); apiFetch("/api/v1/ai/status").then(setEngine).catch(() => {}); }, [load]);

  const t = data?.totals;
  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Canaux & IA")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Pharmacy AI")}</h1>
            <p className="text-sm text-nx-mute">
              {tx("Prévisions calculées sur vos ventes (jusqu'à 15 mois) et votre stock")}
              {engine && <> {tx("· copilote :")} {engine.engine === "claude" ? tx("Claude ({0})", engine.model) : <span className="text-nx-amber">{tx("mode démonstration")}</span>}</>}
            </p>
          </div>
          <button className={btn} onClick={load}>{tx("Actualiser")}</button>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}
        {msg && <div className="rounded-lg border border-nx-ok/40 bg-nx-ok/10 px-4 py-2 text-sm text-nx-ok">{msg}</div>}
        <p className="rounded-lg border border-nx-line bg-nx-panel px-4 py-2 text-xs text-nx-mute">
          {tx("Suggestions uniquement : aucune commande, aucun prix ni aucun stock n'est modifié sans votre validation. L'IA n'autorise aucune délivrance de médicament réglementé, ne modifie aucune ordonnance et ne recommande aucune substitution.")}
        </p>

        {t && (
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Tile label={tx("Articles à recommander")} value={String(data!.reorder.length)} sub={tx("{0} en rupture · {1} critique(s)", t.stockouts, t.critical)} tone={t.stockouts ? "hot" : t.critical ? "amber" : undefined} />
            <Tile label={tx("Coût estimé du réappro")} value={htg(t.reorder_cost)} sub={tx("au dernier coût d'achat")} />
            <Tile label={tx("Valeur à risque de péremption")} value={htg(t.expiry_value)} sub={tx("{0} lot(s) sous 6 mois", data!.expiry.length)} tone={t.expiry_value ? "amber" : undefined} />
            <Tile label={tx("Anomalies")} value={String(t.anomalies)} sub={tx("type(s) de point à vérifier")} tone={t.anomalies ? "amber" : undefined} />
          </section>
        )}

        <div className="grid gap-5 2xl:grid-cols-[1fr_380px]">
          <section className="min-w-0 space-y-3">
            <div className="flex rounded-lg border border-nx-line p-1 text-sm" role="tablist">
              {([["reorder", tx("Réapprovisionnement")], ["forecast", tx("Prévisions")], ["expiry", tx("Péremptions")], ["anomalies", tx("Anomalies")]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                        className={`flex-1 rounded px-3 py-1.5 ${tab === k ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>{l}</button>
              ))}
            </div>
            {data && tab === "reorder" && <ReorderView rows={data.reorder} onDone={async (m) => { setMsg(m); setErr(null); await load(); }} onError={setErr} />}
            {tab === "forecast" && <ForecastView />}
            {data && tab === "expiry" && <ExpiryView rows={data.expiry} />}
            {data && tab === "anomalies" && <AnomalyView rows={data.anomalies} />}
          </section>
          <Copilot />
        </div>
      </div>
    </AppShell>
  );
}

function Tile({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: "hot" | "amber" }) {
  return (
    <div className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <div className="text-xs uppercase tracking-[0.12em] text-nx-mute">{label}</div>
      <div className={`mt-2 text-2xl font-semibold tabular-nums ${tone === "hot" ? "text-nx-hot" : tone === "amber" ? "text-nx-amber" : ""}`}>{value}</div>
      <div className="mt-1 text-xs text-nx-mute">{sub}</div>
    </div>
  );
}

function ReorderView({ rows, onDone, onError }: { rows: Reorder[]; onDone: (m: React.ReactNode) => void; onError: (m: string) => void }) {
  const [sel, setSel] = useState<Record<string, boolean>>(() => Object.fromEntries(rows.filter((r) => r.urgency !== "a_prevoir").map((r) => [r.item_id, true])));
  const [qty, setQty] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const chosen = rows.filter((r) => sel[r.item_id]);
  const q = (r: Reorder) => Number(qty[r.item_id] ?? r.suggested_qty) || 0;
  const total = chosen.reduce((s, r) => s + q(r) * (r.unit_cost ?? 0), 0);

  if (rows.length === 0) return <p className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm text-nx-ok">{tx("✓ Aucun réapprovisionnement nécessaire d'après les ventes récentes.")}</p>;
  return (
    <div className="space-y-3">
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
            <tr className="border-b border-nx-line">
              <th className="px-3 py-3" /><th>{tx("Article")}</th><th>{tx("Urgence")}</th><th className="text-right">{tx("Prévu/jour")}</th><th className="text-right">{tx("Stock")}</th>
              <th className="text-right">{tx("Couverture")}</th><th>{tx("Fournisseur")}</th><th className="text-right">{tx("Quantité")}</th><th className="px-3 text-right">{tx("Coût")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-nx-line">
            {rows.map((r) => (
              <tr key={r.item_id} title={r.reason}>
                <td className="px-3"><input type="checkbox" aria-label={tx("Sélectionner {0}", r.name)} checked={!!sel[r.item_id]} onChange={(e) => setSel({ ...sel, [r.item_id]: e.target.checked })} /></td>
                <td className="py-2">
                  <div className="font-medium">{r.name}</div>
                  <div className="text-xs text-nx-mute">
                    {r.on_order > 0 && tx("{0} déjà en commande · ", num(r.on_order))}{tx("délai")} {r.lead_time_days} j
                    {r.regulated && <span className="text-nx-amber"> {tx("· réglementé")}</span>}
                    {r.low_data && <span className="text-nx-amber"> {tx("· peu de données")}</span>}
                  </div>
                </td>
                <td><span className={`inline-flex items-center gap-1 whitespace-nowrap rounded border px-2 py-0.5 text-[11px] ${URG[r.urgency].cls}`}><span aria-hidden>{URG[r.urgency].icon}</span>{URG[r.urgency].label}</span></td>
                <td className="text-right tabular-nums">{num(r.daily_demand)}</td>
                <td className="text-right tabular-nums">{num(r.stock)}</td>
                <td className={`whitespace-nowrap pr-4 text-right tabular-nums ${r.cover_days < r.lead_time_days ? "text-nx-hot" : ""}`}>{num(r.cover_days)} j</td>
                <td className="text-xs">{r.supplier_name ?? <span className="text-nx-amber">{tx("à renseigner")}</span>}</td>
                <td className="text-right">
                  <input aria-label={tx("Quantité pour {0}", r.name)} inputMode="numeric" value={qty[r.item_id] ?? String(r.suggested_qty)} onChange={(e) => setQty({ ...qty, [r.item_id]: e.target.value })}
                         className="w-20 rounded border border-nx-line bg-nx-bg px-2 py-1 text-right tabular-nums outline-none focus:border-nx-cyan" />
                </td>
                <td className="whitespace-nowrap px-3 text-right tabular-nums">{r.unit_cost ? htg(q(r) * r.unit_cost) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <span className="text-nx-mute">{chosen.length} {tx("article(s) sélectionné(s) ·")} {htg(total)} {tx("au dernier coût d'achat")}</span>
        <button className={btnMain} disabled={busy || chosen.length === 0} onClick={async () => {
          setBusy(true);
          try {
            const r = await apiFetch<{ orders: { order_number: string }[]; skipped: string[] }>("/api/v1/ai/reorder/draft-orders", {
              method: "POST", body: JSON.stringify({ lines: chosen.map((x) => ({ item_type: x.item_type, item_id: x.item_id, quantity: q(x), supplier_id: x.supplier_id })) }) });
            onDone(<>{tx("Bon(s) de commande brouillon créé(s) :")} {r.orders.map((o) => o.order_number).join(", ")}{tx(". À vérifier et envoyer depuis")} <Link className="underline" href="/purchase-orders">{tx("Achats")}</Link>.
              {r.skipped.length > 0 && <> {tx("Sans fournisseur, non inclus :")} {r.skipped.join(", ")}.</>}</>);
          } catch (e: any) { onError(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
        }}>{tx("Préparer les bons de commande (brouillons)")}</button>
      </div>
      <p className="text-xs text-nx-mute">{tx("Quantité suggérée = ventes/jour × (délai fournisseur + 7 j de sécurité + 14 j jusqu'à la prochaine commande) − stock − quantités déjà commandées.")}</p>
    </div>
  );
}

function ExpiryView({ rows }: { rows: Expiry[] }) {
  if (rows.length === 0) return <p className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm text-nx-ok">{tx("✓ Aucun lot à risque dans les 6 prochains mois.")}</p>;
  return (
    <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
          <tr className="border-b border-nx-line"><th className="px-3 py-3">{tx("Article · lot")}</th><th>{tx("Péremption")}</th><th className="text-right">{tx("En stock")}</th><th className="text-right">{tx("À risque")}</th><th className="text-right">{tx("Valeur")}</th><th className="px-3">{tx("Suggestion")}</th></tr>
        </thead>
        <tbody className="divide-y divide-nx-line">
          {rows.map((r) => (
            <tr key={r.batch_id}>
              <td className="px-3 py-2"><div className="font-medium">{r.name}</div><div className="text-xs text-nx-mute">lot {r.lot_number} · {num(r.daily_demand)} vendu(s)/jour</div></td>
              <td className="whitespace-nowrap">
                {new Date(`${r.expiry_date}T12:00:00`).toLocaleDateString(locale())}
                <div className={`text-xs ${r.expired ? "text-nx-hot" : r.days_left < 60 ? "text-nx-amber" : "text-nx-mute"}`}>{r.expired ? tx("⛔ périmé") : tx("dans {0} j", r.days_left)}</div>
              </td>
              <td className="text-right tabular-nums">{num(r.quantity)}</td>
              <td className="text-right tabular-nums">{num(r.at_risk_qty)}</td>
              <td className="whitespace-nowrap text-right tabular-nums">{htg(r.at_risk_value)}</td>
              <td className="px-3 text-xs text-nx-mute">{r.suggestion}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AnomalyView({ rows }: { rows: Anomaly[] }) {
  return (
    <div className="space-y-3">
      {rows.map((a) => (
        <div key={a.code} className="rounded-xl border border-nx-line bg-nx-panel p-4">
          <div className="flex flex-wrap items-center gap-2">
            {a.items.length > 0 ? <span className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] ${SEV[a.severity].cls}`}><span aria-hidden>{SEV[a.severity].icon}</span>{SEV[a.severity].label}</span>
              : <span className="text-xs text-nx-ok">{tx("✓ RAS")}</span>}
            <span className="font-medium">{a.title}</span>
          </div>
          <p className="mt-1 text-sm text-nx-mute">{a.detail}</p>
          {a.items.length > 0 && <ul className="mt-2 list-inside list-disc text-sm">{a.items.slice(0, 10).map((i, k) => <li key={k}>{i.label}</li>)}</ul>}
        </div>
      ))}
    </div>
  );
}

const PROMPTS = [tx("Que dois-je commander cette semaine ?"), tx("Quels lots risquent de périmer ?"), tx("Y a-t-il des anomalies à vérifier ?"), tx("Comment vont les ventes ?")];

function Copilot() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [msgs.length, busy]);

  async function send(q: string) {
    const next: Msg[] = [...msgs, { role: "user", content: q }];
    setMsgs(next); setText(""); setBusy(true);
    try {
      const r = await apiFetch<{ reply: string; tools: string[] }>("/api/v1/ai/copilot", { method: "POST", body: JSON.stringify({ messages: next.map(({ role, content }) => ({ role, content })) }) });
      setMsgs([...next, { role: "assistant", content: r.reply, tools: r.tools }]);
    } catch (e: any) {
      setMsgs([...next, { role: "assistant", content: tx("Erreur : {0}", e?.message ?? "inconnue") }]);
    } finally { setBusy(false); }
  }

  return (
    <aside className="flex flex-col rounded-xl border border-nx-line bg-nx-panel">
      <div className="border-b border-nx-line px-4 py-3">
        <div className="text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Copilote")}</div>
        <div className="text-sm">{tx("Posez une question sur vos ventes, votre stock ou vos achats.")}</div>
      </div>
      <div className="flex-1 space-y-3 overflow-y-auto p-4" style={{ maxHeight: "60vh", minHeight: 320 }}>
        {msgs.length === 0 && (
          <div className="flex flex-wrap gap-2">
            {PROMPTS.map((p) => <button key={p} className="rounded-full border border-nx-line px-3 py-1 text-xs text-nx-mute hover:border-nx-cyan hover:text-nx-cyan" onClick={() => send(p)}>{p}</button>)}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[90%] whitespace-pre-wrap rounded-xl border px-3 py-2 text-sm ${m.role === "user" ? "border-nx-cyan/40 bg-nx-cyan/10" : "border-nx-line bg-nx-panel2"}`}>
              {m.content}
              {m.tools && m.tools.length > 0 && <div className="mt-1 text-[10px] text-nx-mute">{tx("données :")} {Array.from(new Set(m.tools)).join(", ")}</div>}
            </div>
          </div>
        ))}
        {busy && <div className="text-xs text-nx-mute">{tx("Le copilote analyse vos données…")}</div>}
        <div ref={end} />
      </div>
      <form className="flex gap-2 border-t border-nx-line p-3" onSubmit={(e) => { e.preventDefault(); if (text.trim() && !busy) send(text.trim()); }}>
        <input className="w-full rounded border border-nx-line bg-nx-bg px-3 py-2 text-sm outline-none focus:border-nx-cyan" value={text} onChange={(e) => setText(e.target.value)} placeholder={tx("Votre question")} aria-label={tx("Question au copilote")} />
        <button className={btnMain} disabled={busy || !text.trim()}>{tx("Envoyer")}</button>
      </form>
    </aside>
  );
}
