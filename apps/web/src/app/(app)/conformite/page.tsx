"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { downloadBlob } from "@/lib/csv";

/* Conformité : contrôles automatiques (score), liste des substances
   réglementées (référence DPM/MT + ajouts locaux journalisés, sans
   déclassement), registre des réglementés (soldes, régularisation avec
   témoin, export CSV pour l'inspection). */

type Finding = {
  code: string; severity: "critical" | "serious" | "warning"; title: string; detail: string;
  count: number; action: "flag" | "adjust" | null; items: { id: string; label: string }[];
};
type Checks = { score: number; passed: number; total: number; findings: Finding[]; reference_to_verify: number; generated_at: string };
type Substance = {
  id: string; name: string; aliases: string[]; category: string; source: "dpm_mt" | "local";
  reference: string | null; to_verify: boolean; is_active: boolean; reason: string | null; medications: string[];
};
type EventRow = { id: string; action: string; reason: string | null; details: Record<string, any>; at: string; user_name: string | null; substance_name: string | null };
type Balance = {
  medication_id: string; name: string; dci: string | null; substance: string | null; category: string | null;
  register_in: number; register_out: number; register_balance: number; stock: number; gap: number;
};
type Witness = { id: string; name: string };
type BatchRow = { id: string; lot_number: string; expiry_date: string | null };

const CAT_LABEL: Record<string, string> = {
  stupefiant: tx("Stupéfiant"), psychotrope: tx("Psychotrope"), precurseur: tx("Précurseur"), autre: tx("Autre"),
};
const SEV: Record<Finding["severity"], { label: string; icon: string; cls: string }> = {
  critical: { label: tx("Critique"), icon: "⛔", cls: "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" },
  serious: { label: tx("Important"), icon: "▲", cls: "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" },
  warning: { label: tx("À surveiller"), icon: "●", cls: "border-nx-line bg-nx-panel2 text-nx-mute" },
};
const ACTION_LABEL: Record<string, string> = {
  seed: tx("Liste de référence chargée"), add: tx("Substance ajoutée"), deactivate: tx("Substance retirée"),
  reactivate: tx("Substance réactivée"), flag_medication: tx("Médicament marqué réglementé"),
  unflag_refused: tx("Déclassement refusé"), confirm_reference: tx("Liste confirmée avec la DPM/MT"),
};
const num = (v: number) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 3 }).format(v);
const dt = (s: string) => new Date(s).toLocaleString(locale(), { timeZone: "America/Port-au-Prince", dateStyle: "short", timeStyle: "short" });
const todayHt = () => new Intl.DateTimeFormat("en-CA", { timeZone: "America/Port-au-Prince" }).format(new Date());

const input = "w-full rounded border border-nx-line bg-nx-bg px-3 py-2 text-sm text-nx-ink outline-none focus:border-nx-cyan";
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";

export default function ConformitePage() {
  const [tab, setTab] = useState<"checks" | "list" | "register">("checks");
  const [checks, setChecks] = useState<Checks | null>(null);
  const [subs, setSubs] = useState<Substance[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [bal, setBal] = useState<Balance[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [adjustFor, setAdjustFor] = useState<Balance | null>(null);

  const load = useCallback(async () => {
    try {
      const [c, s, e, b] = await Promise.all([
        apiFetch<Checks>("/api/v1/compliance/checks"),
        apiFetch<Substance[]>("/api/v1/compliance/substances"),
        apiFetch<EventRow[]>("/api/v1/compliance/events?limit=100"),
        apiFetch<Balance[]>("/api/v1/compliance/register/balances").catch(() => []),
      ]);
      setChecks(c); setSubs(s); setEvents(e); setBal(b); setErr(null);
    } catch (e: any) {
      setErr(e?.message ?? tx("Erreur"));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function run(fn: () => Promise<any>, ok: string) {
    try { await fn(); setMsg(ok); setErr(null); await load(); }
    catch (e: any) { setErr(e?.message ?? tx("Erreur")); setMsg(null); }
  }

  const flag = (id: string) => run(() => apiFetch(`/api/v1/compliance/medications/${id}/flag`, { method: "POST" }),
    tx("Médicament marqué réglementé : ordonnance exigée et entrées au registre."));

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Administration")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Conformité")}</h1>
            <p className="text-sm text-nx-mute">{tx("Règles DPM/MT (MSPP) · registre des médicaments réglementés · contrôles automatiques")}</p>
          </div>
          <div className="flex rounded-lg border border-nx-line p-1 text-sm" role="tablist">
            {([["checks", tx("Contrôles")], ["list", tx("Liste réglementée")], ["register", tx("Registre")]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                      className={`rounded px-3 py-1.5 ${tab === k ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>{l}</button>
            ))}
          </div>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}
        {msg && <p className="rounded-lg border border-nx-ok/40 bg-nx-ok/10 px-4 py-2 text-sm text-nx-ok">{msg}</p>}

        {checks && checks.reference_to_verify > 0 && (
          <p className="rounded-lg border border-nx-amber/40 bg-nx-amber/10 px-4 py-2 text-sm text-nx-amber">
            ▲ {checks.reference_to_verify} {tx("substance(s) de la liste de départ restent à confirmer avec la liste officielle DPM/MT (onglet « Liste réglementée »).")}
          </p>
        )}

        {tab === "checks" && checks && <ChecksView checks={checks} onFlag={flag}
          onAdjust={(id) => { const b = bal.find((x) => x.medication_id === id); if (b) { setAdjustFor(b); } else { setTab("register"); } }} />}
        {tab === "list" && <ListView subs={subs} events={events} run={run} />}
        {tab === "register" && <RegisterView bal={bal} onAdjust={setAdjustFor} setErr={setErr} />}

        {adjustFor && <AdjustModal b={adjustFor} onClose={() => setAdjustFor(null)}
          onDone={async () => { setAdjustFor(null); setMsg(tx("Régularisation inscrite au registre avec témoin.")); await load(); }} />}
      </div>
    </AppShell>
  );
}

function Panel({ title, children, right }: { title: string; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-nx-line bg-nx-panel p-5">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold uppercase tracking-[0.12em] text-nx-mute">{title}</h2>
        {right}
      </div>
      {children}
    </section>
  );
}

function ChecksView({ checks, onFlag, onAdjust }: { checks: Checks; onFlag: (id: string) => void; onAdjust: (id: string) => void }) {
  const tone = checks.score >= 85 ? "text-nx-ok" : checks.score >= 60 ? "text-nx-amber" : "text-nx-hot";
  const open = checks.findings.filter((f) => f.count > 0);
  return (
    <div className="grid gap-5 xl:grid-cols-3">
      <Panel title={tx("Score de conformité")}>
        <div className={`text-6xl font-semibold tabular-nums ${tone}`}>{checks.score}<span className="text-2xl text-nx-mute"> / 100</span></div>
        <p className="mt-2 text-sm text-nx-mute">{checks.passed} {tx("contrôle(s) sur")} {checks.total} {tx("sans anomalie.")}</p>
        <div className="mt-4 h-2 rounded-full bg-nx-line">
          <div className={`h-2 rounded-full ${checks.score >= 85 ? "bg-nx-ok" : checks.score >= 60 ? "bg-nx-amber" : "bg-nx-hot"}`} style={{ width: `${checks.score}%` }} />
        </div>
        <p className="mt-4 text-xs text-nx-mute">{tx("Pondération : critique ×3, important ×2, à surveiller ×1. Calculé le")} {dt(checks.generated_at)}.</p>
      </Panel>
      <div className="space-y-3 xl:col-span-2">
        {open.length === 0 && <Panel title={tx("Anomalies")}><p className="text-sm text-nx-ok">{tx("✓ Aucune anomalie détectée.")}</p></Panel>}
        {open.map((f) => (
          <div key={f.code} className="rounded-xl border border-nx-line bg-nx-panel p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <span className={`mr-2 inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] ${SEV[f.severity].cls}`}>
                  <span aria-hidden>{SEV[f.severity].icon}</span>{SEV[f.severity].label}
                </span>
                <span className="font-medium">{f.title}</span>
                <span className="ml-2 rounded bg-nx-line px-2 py-0.5 text-xs tabular-nums">{f.count}</span>
                <p className="mt-1 text-sm text-nx-mute">{f.detail}</p>
              </div>
            </div>
            {f.items.length > 0 && (
              <ul className="mt-3 divide-y divide-nx-line border-t border-nx-line text-sm">
                {f.items.slice(0, 12).map((it) => (
                  <li key={it.id} className="flex items-center justify-between gap-3 py-2">
                    <span>{it.label}</span>
                    {f.action === "flag" && <button className={btn} onClick={() => onFlag(it.id)}>{tx("Marquer réglementé")}</button>}
                    {f.action === "adjust" && <button className={btn} onClick={() => onAdjust(it.id)}>{tx("Régulariser")}</button>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
        {checks.findings.filter((f) => f.count === 0).length > 0 && (
          <Panel title={tx("Contrôles conformes")}>
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {checks.findings.filter((f) => f.count === 0).map((f) => (
                <li key={f.code} className="text-nx-mute"><span className="text-nx-ok" aria-hidden>✓ </span>{f.title}</li>
              ))}
            </ul>
          </Panel>
        )}
      </div>
    </div>
  );
}

function ListView({ subs, events, run }: { subs: Substance[]; events: EventRow[]; run: (fn: () => Promise<any>, ok: string) => Promise<void> }) {
  const [form, setForm] = useState({ name: "", category: "psychotrope", aliases: "", reason: "", source: "local", reference: "" });
  const [confirmRef, setConfirmRef] = useState("");
  const [removing, setRemoving] = useState<Substance | null>(null);
  const [why, setWhy] = useState("");
  const toVerify = subs.filter((s) => s.to_verify && s.is_active).length;

  const add = () => run(() => apiFetch("/api/v1/compliance/substances", {
    method: "POST",
    body: JSON.stringify({
      name: form.name.trim(), category: form.category, reason: form.reason.trim(), source: form.source,
      reference: form.reference.trim() || null,
      aliases: form.aliases.split(",").map((a) => a.trim()).filter(Boolean),
    }),
  }).then(() => setForm({ ...form, name: "", aliases: "", reason: "", reference: "" })),
  tx("Substance ajoutée. Les médicaments qui la contiennent sont marqués réglementés à leur prochaine modification ; utilisez l'onglet Contrôles pour les marquer tout de suite."));

  return (
    <div className="grid gap-5 xl:grid-cols-3">
      <div className="space-y-5 xl:col-span-2">
        <Panel title={tx("Substances réglementées ({0} actives)", subs.filter((s) => s.is_active).length)}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                <tr><th className="py-2">{tx("Substance")}</th><th>{tx("Catégorie")}</th><th>{tx("Origine")}</th><th>{tx("Médicaments liés")}</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-nx-line">
                {subs.map((s) => (
                  <tr key={s.id} className={s.is_active ? "" : "opacity-50"}>
                    <td className="py-2">
                      <div className="font-medium">{s.name}</div>
                      {s.aliases.length > 0 && <div className="text-xs text-nx-mute">{s.aliases.join(", ")}</div>}
                    </td>
                    <td>{CAT_LABEL[s.category] ?? s.category}</td>
                    <td>
                      {s.source === "dpm_mt" ? (
                        <span className="inline-flex items-center gap-1 rounded border border-nx-cyan/40 px-2 py-0.5 text-xs text-nx-cyan" title={tx("Ne peut pas être retirée")}>
                          {tx("🔒 DPM/MT")}
                        </span>
                      ) : (
                        <span className="rounded border border-nx-line px-2 py-0.5 text-xs" title={s.reason ?? ""}>{tx("Ajout local")}</span>
                      )}
                      {s.to_verify && s.is_active && <div className="mt-1 text-[11px] text-nx-amber">{tx("▲ à confirmer avec la DPM/MT")}</div>}
                      {!s.is_active && <div className="mt-1 text-[11px] text-nx-mute">{tx("retirée")}</div>}
                    </td>
                    <td className="text-xs text-nx-mute">{s.medications.length ? s.medications.join(", ") : "—"}</td>
                    <td className="text-right">
                      {s.source === "local" && s.is_active && (
                        <button className={btn} onClick={() => { setRemoving(s); setWhy(""); }}>{tx("Retirer")}</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-nx-mute">
            {tx("Les substances DPM/MT ne peuvent pas être retirées ni déclassées. Un médicament dont la DCI ou le nom contient une substance active est marqué réglementé (ordonnance exigée, registre tenu).")}
          </p>
        </Panel>

        <Panel title={tx("Journal des modifications")}>
          <ul className="max-h-96 divide-y divide-nx-line overflow-y-auto text-sm">
            {events.map((e) => (
              <li key={e.id} className="flex flex-wrap justify-between gap-2 py-2">
                <div>
                  <span className={e.action === "unflag_refused" ? "text-nx-hot" : ""}>{ACTION_LABEL[e.action] ?? e.action}</span>
                  {[e.details?.medication, e.substance_name].filter(Boolean).length > 0 && (
                    <span className="text-nx-mute"> · {[e.details?.medication, e.substance_name].filter(Boolean).join(" · ")}</span>
                  )}
                  {e.reason && <div className="text-xs text-nx-mute">{tx("Motif :")} {e.reason}</div>}
                </div>
                <div className="text-right text-xs text-nx-mute">{dt(e.at)}<br />{e.user_name ?? tx("système")}</div>
              </li>
            ))}
            {events.length === 0 && <li className="py-2 text-nx-mute">{tx("Aucun événement.")}</li>}
          </ul>
        </Panel>
      </div>

      <div className="space-y-5">
        <Panel title={tx("Ajouter une substance")}>
          <div className="space-y-3 text-sm">
            <label className="block">{tx("Nom (DCI)")}<input className={input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder={tx("ex. Tramadol")} /></label>
            <label className="block">{tx("Catégorie")}
              <select className={input} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {Object.entries(CAT_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <label className="block">{tx("Autres noms (séparés par des virgules)")}<input className={input} value={form.aliases} onChange={(e) => setForm({ ...form, aliases: e.target.value })} /></label>
            <label className="block">{tx("Origine")}
              <select className={input} value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })}>
                <option value="local">{tx("Ajout local (décision de la pharmacie)")}</option>
                <option value="dpm_mt">{tx("Liste officielle DPM/MT")}</option>
              </select>
            </label>
            {form.source === "dpm_mt" && (
              <label className="block">{tx("Référence du texte DPM/MT")}<input className={input} value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} placeholder={tx("ex. circulaire n°…")} /></label>
            )}
            <label className="block">{tx("Motif (obligatoire, journalisé)")}<textarea className={input} rows={2} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></label>
            <button className={btnMain} disabled={form.name.trim().length < 2 || form.reason.trim().length < 3} onClick={add}>{tx("Ajouter")}</button>
          </div>
        </Panel>

        {toVerify > 0 && (
          <Panel title={tx("Confirmer la liste de départ")}>
            <p className="mb-3 text-sm text-nx-mute">
              {toVerify} {tx("substance(s) proviennent de la liste de départ (conventions internationales). Après vérification avec la liste officielle DPM/MT, indiquez la référence du document.")}
            </p>
            <input className={input} value={confirmRef} onChange={(e) => setConfirmRef(e.target.value)} placeholder={tx("Référence du document DPM/MT")} />
            <button className={`${btnMain} mt-3`} disabled={confirmRef.trim().length < 3}
                    onClick={() => run(() => apiFetch("/api/v1/compliance/substances/confirm-reference", { method: "POST", body: JSON.stringify({ reason: confirmRef.trim() }) }),
                      tx("Liste de départ confirmée avec la DPM/MT."))}>
              {tx("Confirmer")}
            </button>
          </Panel>
        )}
      </div>

      {removing && (
        <Modal title={tx("Retirer « {0} »", removing.name)} onClose={() => setRemoving(null)}>
          <p className="mb-3 text-sm text-nx-mute">{tx("Le retrait est journalisé. Les médicaments déjà marqués restent réglementés.")}</p>
          <textarea className={input} rows={3} value={why} onChange={(e) => setWhy(e.target.value)} placeholder={tx("Motif du retrait")} />
          <div className="mt-4 flex justify-end gap-2">
            <button className={btn} onClick={() => setRemoving(null)}>{tx("Annuler")}</button>
            <button className={btnMain} disabled={why.trim().length < 3}
                    onClick={async () => { const s = removing; setRemoving(null);
                      await run(() => apiFetch(`/api/v1/compliance/substances/${s.id}/deactivate`, { method: "POST", body: JSON.stringify({ reason: why.trim() }) }), tx("Substance retirée de la liste.")); }}>
              {tx("Retirer")}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function RegisterView({ bal, onAdjust, setErr }: { bal: Balance[]; onAdjust: (b: Balance) => void; setErr: (s: string | null) => void }) {
  const t = todayHt();
  const [from, setFrom] = useState(() => { const d = new Date(`${t}T12:00:00`); d.setDate(d.getDate() - 29); return d.toISOString().slice(0, 10); });
  const [to, setTo] = useState(t);

  async function exportCsv() {
    const token = localStorage.getItem("access_token");
    const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/compliance/register/export?from=${from}&to=${to}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : undefined });
    if (!res.ok) { setErr(tx("Export impossible (HTTP {0})", res.status)); return; }
    downloadBlob(await res.blob(), `registre-reglementes-${from}-${to}.csv`);
  }

  return (
    <div className="space-y-5">
      <Panel title={tx("Soldes du registre et stock physique")}
             right={<div className="flex flex-wrap items-center gap-2 text-sm">
               <label className="text-nx-mute">{tx("Du")} <input type="date" className="rounded border border-nx-line bg-nx-bg px-2 py-1" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
               <label className="text-nx-mute">{tx("au")} <input type="date" className="rounded border border-nx-line bg-nx-bg px-2 py-1" value={to} onChange={(e) => setTo(e.target.value)} /></label>
               <button className={btn} onClick={exportCsv}>{tx("Exporter le registre (CSV)")}</button>
             </div>}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
              <tr><th className="py-2">{tx("Médicament")}</th><th>{tx("Substance")}</th><th className="text-right">{tx("Entrées")}</th><th className="text-right">{tx("Sorties")}</th>
                <th className="text-right">{tx("Solde registre")}</th><th className="text-right">{tx("Stock")}</th><th className="text-right">{tx("Écart")}</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-nx-line">
              {bal.map((b) => (
                <tr key={b.medication_id}>
                  <td className="py-2"><div className="font-medium">{b.name}</div><div className="text-xs text-nx-mute">{b.dci}</div></td>
                  <td>{b.substance ?? <span className="text-nx-mute">{tx("liste locale / manuel")}</span>}{b.category && <div className="text-xs text-nx-mute">{CAT_LABEL[b.category]}</div>}</td>
                  <td className="text-right tabular-nums">{num(b.register_in)}</td>
                  <td className="text-right tabular-nums">{num(b.register_out)}</td>
                  <td className="text-right tabular-nums">{num(b.register_balance)}</td>
                  <td className="text-right tabular-nums">{num(b.stock)}</td>
                  <td className={`text-right tabular-nums ${b.gap ? "text-nx-hot" : "text-nx-ok"}`}>{b.gap ? `${b.gap > 0 ? "+" : ""}${num(b.gap)}` : "✓ 0"}</td>
                  <td className="text-right"><button className={btn} onClick={() => onAdjust(b)}>{tx("Régulariser")}</button></td>
                </tr>
              ))}
              {bal.length === 0 && <tr><td colSpan={8} className="py-3 text-nx-mute">{tx("Aucun médicament réglementé.")}</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-xs text-nx-mute">
          {tx("Écart = stock physique − solde du registre. Les sorties détaillées (ordonnance, prescripteur, opérateur) sont dans « Médicaments réglementés » et dans l'export.")}
        </p>
      </Panel>
    </div>
  );
}

function AdjustModal({ b, onClose, onDone }: { b: Balance; onClose: () => void; onDone: () => void }) {
  const [witnesses, setWitnesses] = useState<Witness[]>([]);
  const [batches, setBatches] = useState<BatchRow[]>([]);
  const [f, setF] = useState({
    batch_id: "", direction: b.gap >= 0 ? "in" : "out", quantity: b.gap ? String(Math.abs(b.gap)) : "", reason: "", witness_id: "",
  });
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<Witness[]>("/api/v1/compliance/witnesses").then(setWitnesses).catch(() => {});
    apiFetch<{ items: BatchRow[] }>(`/api/v1/batches?item_type=medication&item_id=${b.medication_id}&size=100`)
      .then((r) => { setBatches(r.items); if (r.items[0]) setF((x) => ({ ...x, batch_id: r.items[0].id })); }).catch(() => {});
  }, [b.medication_id]);

  async function save() {
    try {
      await apiFetch("/api/v1/compliance/register/adjustments", {
        method: "POST",
        body: JSON.stringify({ medication_id: b.medication_id, batch_id: f.batch_id, direction: f.direction,
          quantity: Number(f.quantity), reason: f.reason.trim(), witness_id: f.witness_id }),
      });
      onDone();
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }

  const ok = f.batch_id && f.witness_id && Number(f.quantity) > 0 && f.reason.trim().length >= 3;
  return (
    <Modal title={tx("Régulariser le registre · {0}", b.name)} onClose={onClose}>
      <p className="mb-3 text-sm text-nx-mute">
        {tx("Registre")} {num(b.register_balance)} {tx("· stock")} {num(b.stock)}{tx(". L'écriture est définitive et signée par vous et un témoin.")}
      </p>
      {err && <p className="mb-3 rounded border border-nx-hot/50 bg-nx-hot/10 px-3 py-2 text-sm text-nx-hot">{err}</p>}
      <div className="grid gap-3 text-sm sm:grid-cols-2">
        <label className="block">{tx("Lot")}
          <select className={input} value={f.batch_id} onChange={(e) => setF({ ...f, batch_id: e.target.value })}>
            {batches.length === 0 && <option value="">{tx("Aucun lot")}</option>}
            {batches.map((x) => <option key={x.id} value={x.id}>{x.lot_number}{x.expiry_date ? tx(" · exp. {0}", x.expiry_date) : ""}</option>)}
          </select>
        </label>
        <label className="block">{tx("Sens")}
          <select className={input} value={f.direction} onChange={(e) => setF({ ...f, direction: e.target.value })}>
            <option value="in">{tx("Entrée (ouverture, oubli de saisie)")}</option>
            <option value="out">{tx("Sortie (casse, destruction, perte)")}</option>
          </select>
        </label>
        <label className="block">{tx("Quantité")}<input type="number" min="0" step="any" className={input} value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })} /></label>
        <label className="block">{tx("Témoin")}
          <select className={input} value={f.witness_id} onChange={(e) => setF({ ...f, witness_id: e.target.value })}>
            <option value="">{tx("Choisir…")}</option>
            {witnesses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </label>
        <label className="block sm:col-span-2">{tx("Motif")}<textarea className={input} rows={2} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder={tx("ex. Ouverture du registre, reprise du stock existant")} /></label>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
        <button className={btnMain} disabled={!ok} onClick={save}>{tx("Inscrire au registre")}</button>
      </div>
    </Modal>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={title} className="w-full max-w-xl rounded-xl border border-nx-line bg-nx-panel p-5 text-nx-ink" onClick={(e) => e.stopPropagation()}>
        <h3 className="mb-3 text-lg font-semibold">{title}</h3>
        {children}
      </div>
    </div>
  );
}
