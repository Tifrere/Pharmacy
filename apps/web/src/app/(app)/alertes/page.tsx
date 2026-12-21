"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

/* Alertes intelligentes : signaux calculés en continu (stock, péremption, demande, anomalies, caisse),
   acquittement par l'équipe, notifications e-mail / WhatsApp. Les alertes ne décident de rien. */

type Alert = {
  id: string; rule: string; severity: "critical" | "serious" | "warning" | "info"; severity_label: string; title: string;
  detail: string | null; action: string | null; link: string | null; status: "open" | "acknowledged" | "resolved";
  occurrences: number; first_seen_at: string; last_seen_at: string; acknowledged_by: string | null;
  acknowledged_at: string | null; ack_note: string | null; resolved_at: string | null; notified_at: string | null;
};
type Summary = { open: number; acknowledged: number; by_severity: Record<string, number>; last_evaluated_at: string | null };
type Rule = { code: string; label: string; description: string; severity: string; severity_label: string; enabled: boolean };
type Settings = { disabled_rules: string[]; emails: string[]; whatsapp_numbers: string[]; notify_min_severity: string; last_evaluated_at: string | null; email_mode: string; whatsapp_mode: string };
type Notif = { id: string; channel: string; recipient: string; status: string; error: string | null; alerts: number; created_at: string };

const dt = (v: string | null) => (v ? new Date(v).toLocaleString(locale(), { timeZone: "America/Port-au-Prince", dateStyle: "short", timeStyle: "short" }) : "—");
const SEV: Record<string, { label: string; icon: string; cls: string }> = {
  critical: { label: tx("Critique"), icon: "⛔", cls: "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" },
  serious: { label: tx("Important"), icon: "▲", cls: "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" },
  warning: { label: tx("À surveiller"), icon: "●", cls: "border-nx-line text-nx-ink" },
  info: { label: tx("Info"), icon: "i", cls: "border-nx-line text-nx-mute" },
};
const NSTATUS: Record<string, { label: string; cls: string }> = {
  sent: { label: tx("Envoyé"), cls: "text-nx-ok" }, demo: { label: tx("Simulé (démo)"), cls: "text-nx-amber" }, failed: { label: tx("Échec"), cls: "text-nx-hot" },
};
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";

export default function AlertesPage() {
  const [state, setState] = useState<"active" | "resolved" | "all">("active");
  const [severity, setSeverity] = useState<string>("");
  const [rows, setRows] = useState<Alert[] | null>(null);
  const [sum, setSum] = useState<Summary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(false);

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ state, ...(severity ? { severity } : {}) });
      const [a, s] = await Promise.all([apiFetch<Alert[]>(`/api/v1/alerts?${qs}`), apiFetch<Summary>("/api/v1/alerts/summary")]);
      setRows(a); setSum(s); setErr(null);
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }, [state, severity]);
  useEffect(() => { load(); }, [load]);

  const evaluate = async () => {
    setBusy(true);
    try {
      const r = await apiFetch<{ created: number; resolved: number; active: number; notified: number }>("/api/v1/alerts/evaluate", { method: "POST" });
      setMsg(tx("Analyse terminée : {0} alerte(s) active(s), {1} nouvelle(s), {2} résolue(s){3}.", r.active, r.created, r.resolved, r.notified ? `, ${r.notified} notifiée(s)` : ""));
      await load();
      window.dispatchEvent(new Event("nx-alerts-changed"));
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
  };

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Pilotage")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Alertes intelligentes")}</h1>
            <p className="text-sm text-nx-mute">{tx("Analyse automatique toutes les 15 minutes · dernière :")} {dt(sum?.last_evaluated_at ?? null)}</p>
          </div>
          <div className="flex gap-2">
            <button className={btn} onClick={() => setShowSettings((v) => !v)} aria-expanded={showSettings}>{tx("Règles & notifications")}</button>
            <button className={btnMain} onClick={evaluate} disabled={busy}>{busy ? tx("Analyse…") : tx("Analyser maintenant")}</button>
          </div>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}
        {msg && <p className="rounded-lg border border-nx-ok/40 bg-nx-ok/10 px-4 py-2 text-sm text-nx-ok">{msg}</p>}

        {sum && (
          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {(["critical", "serious", "warning"] as const).map((k) => (
              <button key={k} onClick={() => { setState("active"); setSeverity(severity === k ? "" : k); }} aria-pressed={severity === k}
                      className={`rounded-xl border bg-nx-panel p-4 text-left transition hover:border-nx-cyan ${severity === k ? "border-nx-cyan" : "border-nx-line"}`}>
                <div className="flex items-center gap-2 text-xs uppercase tracking-wide text-nx-mute"><span aria-hidden className={SEV[k].cls.split(" ").pop()}>{SEV[k].icon}</span>{SEV[k].label}</div>
                <div className={`mt-2 text-2xl font-semibold tabular-nums ${sum.by_severity[k] && k === "critical" ? "text-nx-hot" : sum.by_severity[k] && k === "serious" ? "text-nx-amber" : ""}`}>{sum.by_severity[k] ?? 0}</div>
                <div className="text-xs text-nx-mute">ouverte(s)</div>
              </button>
            ))}
            <div className="rounded-xl border border-nx-line bg-nx-panel p-4">
              <div className="text-xs uppercase tracking-wide text-nx-mute">{tx("Prises en charge")}</div>
              <div className="mt-2 text-2xl font-semibold tabular-nums">{sum.acknowledged}</div>
              <div className="text-xs text-nx-mute">{tx("acquittée(s), toujours actives")}</div>
            </div>
          </section>
        )}

        {showSettings && <SettingsPanel onSaved={(m) => { setMsg(m); load(); }} onError={setErr} />}

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex rounded-lg border border-nx-line p-1 text-sm" role="tablist">
            {([["active", tx("Actives")], ["resolved", tx("Résolues")], ["all", tx("Toutes")]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={state === k} onClick={() => setState(k)}
                      className={`rounded px-3 py-1.5 ${state === k ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>{l}</button>
            ))}
          </div>
          {severity && <button className="text-xs text-nx-cyan hover:underline" onClick={() => setSeverity("")}>{tx("Filtre :")} {SEV[severity].label} ✕</button>}
        </div>

        {rows && rows.length === 0 && (
          <p className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm text-nx-ok">✓ {state === "active" ? tx("Aucune alerte active.") : tx("Aucune alerte.")}</p>
        )}
        <ul className="space-y-2">
          {rows?.map((a) => <AlertCard key={a.id} a={a} onChanged={load} onError={setErr} />)}
        </ul>

        <Notifications />
        <p className="text-xs text-nx-mute">
          {tx("Les alertes sont des signaux calculés : elles ne délivrent rien, ne modifient aucune ordonnance et ne remplacent pas la décision du pharmacien.")}
        </p>
      </div>
    </AppShell>
  );
}

function AlertCard({ a, onChanged, onError }: { a: Alert; onChanged: () => void; onError: (m: string) => void }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const ack = async () => {
    try {
      await apiFetch(`/api/v1/alerts/${a.id}/acknowledge`, { method: "POST", body: JSON.stringify({ note: note || null }) });
      setOpen(false); onChanged(); window.dispatchEvent(new Event("nx-alerts-changed"));
    } catch (e: any) { onError(e?.message ?? tx("Erreur")); }
  };
  const s = SEV[a.severity];
  return (
    <li className={`rounded-xl border bg-nx-panel p-4 ${a.status === "open" && a.severity === "critical" ? "border-nx-hot/50" : "border-nx-line"} ${a.status !== "open" ? "opacity-80" : ""}`}>
      <div className="flex flex-wrap items-start gap-3">
        <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border px-2 py-0.5 text-[11px] ${s.cls}`}><span aria-hidden>{s.icon}</span>{s.label}</span>
        <div className="min-w-0 flex-1">
          <div className="font-medium">{a.title}</div>
          {a.detail && <div className="text-sm text-nx-mute">{a.detail}</div>}
          {a.action && <div className="mt-1 text-sm">→ {a.action}</div>}
          <div className="mt-1 text-xs text-nx-mute">
            {tx("Détectée le")} {dt(a.first_seen_at)}{a.occurrences > 1 && tx(" · vue {0} fois", a.occurrences)}
            {a.notified_at && tx(" · notifiée le {0}", dt(a.notified_at))}
            {a.status === "acknowledged" && <span className="text-nx-cyan"> {tx("· prise en charge par")} {a.acknowledged_by ?? "?"} {tx("le")} {dt(a.acknowledged_at)}{a.ack_note && ` (« ${a.ack_note} »)`}</span>}
            {a.status === "resolved" && <span className="text-nx-ok"> {tx("· résolue le")} {dt(a.resolved_at)}</span>}
          </div>
        </div>
        <div className="flex shrink-0 gap-2">
          {a.link && <Link href={a.link} className={btn}>{tx("Ouvrir")}</Link>}
          {a.status === "open" && <button className={btn} onClick={() => setOpen((v) => !v)}>{tx("Prendre en charge")}</button>}
        </div>
      </div>
      {open && (
        <div className="mt-3 flex flex-wrap gap-2">
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder={tx("Note (facultative) : ce qui est fait")}
                 aria-label={tx("Note de prise en charge")} className="min-w-[260px] flex-1 rounded border border-nx-line bg-nx-bg px-3 py-1.5 text-sm outline-none focus:border-nx-cyan" />
          <button className={btnMain} onClick={ack}>{tx("Confirmer")}</button>
        </div>
      )}
    </li>
  );
}

function SettingsPanel({ onSaved, onError }: { onSaved: (m: string) => void; onError: (m: string) => void }) {
  const [rules, setRules] = useState<Rule[] | null>(null);
  const [st, setSt] = useState<Settings | null>(null);
  const [emails, setEmails] = useState("");
  const [numbers, setNumbers] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    Promise.all([apiFetch<Rule[]>("/api/v1/alerts/rules"), apiFetch<Settings>("/api/v1/alerts/settings")]).then(([r, s]) => {
      setRules(r); setSt(s); setEmails(s.emails.join(", ")); setNumbers(s.whatsapp_numbers.join(", "));
    }).catch((e) => onError(e?.message ?? tx("Erreur")));
  }, [onError]);
  if (!rules || !st) return null;
  const split = (v: string) => v.split(/[,;\n]/).map((x) => x.trim()).filter(Boolean);
  const save = async () => {
    setSaving(true);
    try {
      const out = await apiFetch<Settings>("/api/v1/alerts/settings", { method: "PUT", body: JSON.stringify({
        disabled_rules: rules.filter((r) => !r.enabled).map((r) => r.code), emails: split(emails),
        whatsapp_numbers: split(numbers), notify_min_severity: st.notify_min_severity }) });
      setSt(out); setEmails(out.emails.join(", ")); setNumbers(out.whatsapp_numbers.join(", "));
      onSaved(tx("Réglages des alertes enregistrés. Ils s'appliquent dès la prochaine analyse."));
    } catch (e: any) { onError(e?.message ?? tx("Erreur")); } finally { setSaving(false); }
  };
  return (
    <section className="grid gap-5 rounded-xl border border-nx-cyan/30 bg-nx-panel p-5 lg:grid-cols-2">
      <div>
        <h2 className="mb-2 font-semibold">{tx("Règles surveillées")}</h2>
        <ul className="space-y-2">
          {rules.map((r) => (
            <li key={r.code}>
              <label className="flex cursor-pointer items-start gap-3">
                <input type="checkbox" className="mt-1" checked={r.enabled}
                       onChange={(e) => setRules(rules.map((x) => (x.code === r.code ? { ...x, enabled: e.target.checked } : x)))} />
                <span><span className="text-sm font-medium">{r.label}</span> <span className="text-xs text-nx-mute">· {r.severity_label}</span>
                  <span className="block text-xs text-nx-mute">{r.description}</span></span>
              </label>
            </li>
          ))}
        </ul>
      </div>
      <div className="space-y-4">
        <h2 className="font-semibold">{tx("Notifications")}</h2>
        {(st.email_mode === "demo" || st.whatsapp_mode === "demo") && (
          <p className="rounded-lg border border-nx-amber/50 bg-nx-amber/10 px-3 py-2 text-xs text-nx-amber">
            {tx("Mode démonstration :")} {st.email_mode === "demo" && tx("e-mail sans serveur SMTP (SMTP_HOST vide)")}{st.email_mode === "demo" && st.whatsapp_mode === "demo" && " · "}
            {st.whatsapp_mode === "demo" && tx("WhatsApp sur le canal démo")}{tx(". Les envois sont enregistrés mais pas transmis.")}
          </p>
        )}
        <label className="block text-sm">E-mails <span className="text-xs text-nx-mute">{tx("(séparés par des virgules)")}</span>
          <input value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="pharmacien@exemple.ht" className="mt-1 w-full rounded border border-nx-line bg-nx-bg px-3 py-1.5" />
        </label>
        <label className="block text-sm">{tx("Numéros WhatsApp")} <span className="text-xs text-nx-mute">{tx("(format international)")}</span>
          <input value={numbers} onChange={(e) => setNumbers(e.target.value)} placeholder="+509 3700 0000" className="mt-1 w-full rounded border border-nx-line bg-nx-bg px-3 py-1.5" />
        </label>
        <label className="block text-sm">{tx("Notifier à partir de")}
          <select value={st.notify_min_severity} onChange={(e) => setSt({ ...st, notify_min_severity: e.target.value })} className="mt-1 w-full rounded border border-nx-line bg-nx-bg px-3 py-1.5">
            <option value="critical">{tx("Critique seulement")}</option>
            <option value="serious">{tx("Important et critique")}</option>
            <option value="warning">{tx("À surveiller et plus")}</option>
          </select>
        </label>
        <p className="text-xs text-nx-mute">{tx("Une alerte n'est notifiée qu'une fois, puis à nouveau seulement si elle s'aggrave. Les alertes d'une même analyse sont regroupées en un seul message par destinataire.")}</p>
        <button className={btnMain} onClick={save} disabled={saving}>{saving ? tx("Enregistrement…") : tx("Enregistrer")}</button>
      </div>
    </section>
  );
}

function Notifications() {
  const [rows, setRows] = useState<Notif[] | null>(null);
  useEffect(() => { apiFetch<Notif[]>("/api/v1/alerts/notifications?limit=10").then(setRows).catch(() => {}); }, []);
  if (!rows || rows.length === 0) return null;
  return (
    <section>
      <h2 className="mb-2 font-semibold">{tx("Dernières notifications")}</h2>
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
            <tr className="border-b border-nx-line"><th className="px-3 py-2">{tx("Date")}</th><th>{tx("Canal")}</th><th>{tx("Destinataire")}</th><th className="text-right">{tx("Alertes")}</th><th className="px-3">{tx("Statut")}</th></tr>
          </thead>
          <tbody className="divide-y divide-nx-line">
            {rows.map((n) => (
              <tr key={n.id}>
                <td className="whitespace-nowrap px-3 py-2">{dt(n.created_at)}</td>
                <td>{n.channel === "email" ? "E-mail" : "WhatsApp"}</td>
                <td>{n.recipient}</td>
                <td className="text-right tabular-nums">{n.alerts}</td>
                <td className={`px-3 ${NSTATUS[n.status]?.cls ?? ""}`} title={n.error ?? undefined}>{NSTATUS[n.status]?.label ?? n.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
