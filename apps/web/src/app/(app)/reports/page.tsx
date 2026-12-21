"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { getFreshToken } from "@/lib/auth";
import { downloadBlob } from "@/lib/csv";

/* Rapports : catalogue des rapports du moteur générique. Chaque rapport se paramètre,
   s'affiche en aperçu, se génère en PDF, Excel, CSV ou JSON et reste archivé dans l'historique. */

type Param = { name: string; label: string; kind: string; required: boolean; default: any; min: number | null; max: number | null };
type Report = {
  code: string; title: string; category: string; category_label: string; frequency: string; audience: string;
  description: string; formats: string[]; permission: string; allowed: boolean; available: boolean; params: Param[];
  schedulable?: boolean;
};
type Catalog = { categories: Record<string, string>; reports: Report[] };
type Col = { key: string; label: string; kind: string; align: string | null };
type Section = { title: string; columns: Col[]; rows: Record<string, any>[]; note: string | null; totals: Record<string, any> | null; in_pdf: boolean };
type Kpi = { label: string; value: any; kind: string; hint: string | null; tone: string | null };
type Result = { title: string; subtitle: string; kpis: Kpi[]; sections: Section[]; notes: string[]; signatures: string[] };
type Schedule = {
  id: string; report_code: string; report_title: string; name: string; format: string; period: string | null; period_label: string | null;
  params: Record<string, any>; frequency: string; hour: number; minute: number; weekday: number | null; day_of_month: number | null; when: string;
  emails: string[]; whatsapp_numbers: string[]; is_active: boolean; next_run_at: string | null; last_run_at: string | null;
  last_status: string | null; last_error: string | null; created_by: string | null;
};
type Options = {
  periods: Record<string, string>; frequencies: Record<string, string>; weekdays: string[]; timezone: string;
  email_mode: "smtp" | "demo"; scheduler_enabled: boolean; can_schedule: boolean;
};
type Delivery = { id: string; channel: string; recipient: string; status: string; error: string | null; created_at: string; title?: string };
type Execution = {
  id: string; report_code: string; title: string; params: Record<string, any>; format: string; status: string;
  file_name: string; size_bytes: number; summary: { subtitle?: string }; duration_ms: number; created_at: string; created_by: string | null;
  trigger?: string;
};

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const nf = (d: number) => new Intl.NumberFormat(locale(), { minimumFractionDigits: d, maximumFractionDigits: d });
function fmt(v: any, kind: string): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v !== "number") {
    if (kind === "date" && /^\d{4}-\d{2}-\d{2}/.test(v)) return new Date(v.slice(0, 10) + "T12:00:00").toLocaleDateString(locale());
    if (kind === "datetime" && /^\d{4}-\d{2}-\d{2}T/.test(v)) return v.slice(8, 10) + "/" + v.slice(5, 7) + "/" + v.slice(0, 4) + " " + v.slice(11, 16);
    return String(v);
  }
  if (kind === "money") return `${nf(2).format(v)} HTG`;
  if (kind === "int") return nf(0).format(v);
  if (kind === "qty") return Number.isInteger(v) ? nf(0).format(v) : nf(2).format(v);
  if (kind === "pct") return `${nf(1).format(v)} %`;
  if (kind === "days") return `${nf(0).format(v)} j`;
  return String(v);
}
const NUMERIC = new Set(["money", "int", "qty", "pct", "days"]);
const FORMAT_LABEL: Record<string, string> = { pdf: "PDF", xlsx: tx("Excel"), csv: "CSV", json: "JSON" };
const CAT_STYLE: Record<string, string> = {
  operational: "text-nx-cyan border-nx-cyan/40",
  management: "text-nx-ok border-nx-ok/40",
  strategic: "text-nx-amber border-nx-amber/40",
  compliance: "text-nx-hot border-nx-hot/40",
  expenses: "text-violet-300 border-violet-300/40",
};
const TONE: Record<string, string> = { ok: "text-nx-ok", warn: "text-nx-amber", bad: "text-nx-hot" };
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";
const input = "w-full rounded border border-nx-line bg-nx-panel2 px-2 py-1.5 text-sm text-nx-ink focus:border-nx-cyan focus:outline-none";

async function download(ex: Execution) {
  const token = await getFreshToken();
  const r = await fetch(`${API}/api/v1/reports/executions/${ex.id}/download`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!r.ok) throw new Error(tx("Téléchargement impossible (HTTP {0})", r.status));
  downloadBlob(await r.blob(), ex.file_name);
}

function paramsLabel(p: Record<string, any>): string {
  const parts: string[] = [];
  if (p.date) parts.push(fmt(p.date, "date"));
  if (p.as_of) parts.push(tx("au {0}", fmt(p.as_of, "date")));
  if (p.date_from && p.date_to) parts.push(`${fmt(p.date_from, "date")} → ${fmt(p.date_to, "date")}`);
  if (p.horizon_days) parts.push(`${p.horizon_days} j`);
  if (p.warehouse_id) parts.push(tx("1 entrepôt"));
  if (p.session_id) parts.push(tx("session choisie"));
  return parts.join(" · ") || tx("paramètres par défaut");
}

const dt = (v: string | null) => (v ? new Date(v).toLocaleString(locale(), { timeZone: "America/Port-au-Prince", dateStyle: "short", timeStyle: "short" }) : "—");
const STATUS: Record<string, { label: string; cls: string }> = {
  success: { label: tx("Envoyé"), cls: "text-nx-ok" },
  partial: { label: tx("Envoi partiel"), cls: "text-nx-amber" },
  error: { label: tx("Échec"), cls: "text-nx-hot" },
  sent: { label: tx("Envoyé"), cls: "text-nx-ok" },
  demo: { label: tx("Simulé (démo)"), cls: "text-nx-amber" },
  failed: { label: tx("Échec"), cls: "text-nx-hot" },
};
/* Suggestions de planification selon le rapport : fréquence, heure, période */
const SUGGEST: Record<string, { frequency: string; hour: number; period: string; day_of_month?: number; weekday?: number }> = {
  daily_sales: { frequency: "daily", hour: 23, period: "today" },
  z_report: { frequency: "daily", hour: 22, period: "today" },
  stockouts: { frequency: "daily", hour: 7, period: "today" },
  expiring: { frequency: "weekly", hour: 7, period: "today", weekday: 0 },
  finance_period: { frequency: "weekly", hour: 7, period: "previous_week", weekday: 0 },
  stock_valuation: { frequency: "monthly", hour: 6, period: "previous_month", day_of_month: 1 },
};
const DEFAULT_SUGGEST = { frequency: "monthly", hour: 7, period: "previous_month", day_of_month: 1 };
const splitList = (v: string) => v.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean);

export default function ReportsPage() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [history, setHistory] = useState<Execution[]>([]);
  const [cat, setCat] = useState<string>("all");
  const [q, setQ] = useState("");
  const [showPlanned, setShowPlanned] = useState(true);
  const [open, setOpen] = useState<Report | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [options, setOptions] = useState<Options | null>(null);
  const [schedules, setSchedules] = useState<Schedule[]>([]);

  const loadHistory = useCallback(() => {
    apiFetch<Execution[]>("/api/v1/reports/executions?limit=12").then(setHistory).catch(() => {});
    apiFetch<Schedule[]>("/api/v1/reports/schedules").then(setSchedules).catch(() => {});
  }, []);
  useEffect(() => {
    const c = new URLSearchParams(window.location.search).get("category");
    if (c) setCat(c);
  }, []);
  useEffect(() => {
    apiFetch<Catalog>("/api/v1/reports").then(setCatalog).catch((e) => setErr(e?.message ?? tx("Erreur")));
    apiFetch<Options>("/api/v1/reports/scheduling/options").then(setOptions).catch(() => {});
    loadHistory();
  }, [loadHistory]);

  const reports = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (catalog?.reports ?? []).filter((r) =>
      (cat === "all" || r.category === cat) && (showPlanned || r.available) &&
      (!term || `${r.title} ${r.description} ${r.audience}`.toLowerCase().includes(term)));
  }, [catalog, cat, q, showPlanned]);
  const counts = useMemo(() => {
    const all = catalog?.reports ?? [];
    return { available: all.filter((r) => r.available).length, planned: all.filter((r) => !r.available).length };
  }, [catalog]);

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Pilotage")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Rapports")}</h1>
            <p className="text-sm text-nx-mute">
              {counts.available} {tx("rapports disponibles")}{counts.planned ? tx(" · {0} prévus", counts.planned) : ""} {tx("· PDF, Excel, CSV et JSON, archivés dans l'historique")}
            </p>
          </div>
          <div className="flex gap-2 text-sm">
            <Link href="/reports/stockouts" className={btn}>{tx("Écran ruptures")}</Link>
            <Link href="/reports/expiring" className={btn}>{tx("Écran péremptions")}</Link>
          </div>
        </header>

        {err && <div className="rounded border border-nx-hot/50 bg-nx-hot/10 p-3 text-sm text-nx-hot">{err}</div>}

        <div className="flex flex-wrap items-center gap-2">
          {[["all", tx("Tous")], ...Object.entries(catalog?.categories ?? {})].map(([k, label]) => (
            <button key={k} onClick={() => setCat(k)}
              className={`rounded-full border px-3 py-1 text-sm ${cat === k ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line text-nx-mute hover:text-nx-ink"}`}>
              {label}
            </button>
          ))}
          <input className="ml-auto w-56 rounded border border-nx-line bg-nx-panel2 px-3 py-1.5 text-sm focus:border-nx-cyan focus:outline-none"
            placeholder={tx("Rechercher un rapport…")} value={q} onChange={(e) => setQ(e.target.value)} />
          {counts.planned > 0 && (
            <label className="flex items-center gap-2 text-sm text-nx-mute">
              <input type="checkbox" checked={showPlanned} onChange={(e) => setShowPlanned(e.target.checked)} /> {tx("Afficher les rapports prévus")}
            </label>
          )}
        </div>

        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {reports.map((r) => (
            <button key={r.code} disabled={!r.available || !r.allowed} onClick={() => setOpen(r)}
              className={`group flex flex-col rounded-lg border bg-nx-panel p-4 text-left transition ${r.available && r.allowed ? "border-nx-line hover:border-nx-cyan" : "border-dashed border-nx-line opacity-60"}`}>
              <div className="flex items-start justify-between gap-2">
                <span className={`rounded border px-2 py-0.5 text-[11px] uppercase tracking-wider ${CAT_STYLE[r.category]}`}>{r.category_label}</span>
                {!r.available ? <span className="text-xs text-nx-mute">{tx("Prévu")}</span>
                  : !r.allowed ? <span className="text-xs text-nx-amber">{tx("Accès restreint")}</span>
                  : <span className="text-xs text-nx-ok">{tx("● Disponible")}</span>}
              </div>
              <h2 className="mt-3 text-lg font-semibold group-hover:text-nx-cyan">{r.title}</h2>
              <p className="mt-1 flex-1 text-sm text-nx-mute">{r.description}</p>
              <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                <dt className="text-nx-mute">{tx("Fréquence")}</dt><dd>{r.frequency}</dd>
                <dt className="text-nx-mute">{tx("Pour")}</dt><dd>{r.audience}</dd>
              </dl>
              <div className="mt-3 flex gap-1.5">
                {r.formats.map((f) => <span key={f} className="rounded bg-nx-panel2 px-1.5 py-0.5 text-[11px] text-nx-mute">{FORMAT_LABEL[f]}</span>)}
              </div>
            </button>
          ))}
          {catalog && reports.length === 0 && <p className="text-sm text-nx-mute">{tx("Aucun rapport ne correspond.")}</p>}
        </div>

        <Schedules rows={schedules} options={options} reload={loadHistory} onError={setErr} />

        <section className="rounded-lg border border-nx-line bg-nx-panel">
          <div className="flex items-center justify-between border-b border-nx-line px-4 py-3">
            <h2 className="font-semibold">{tx("Dernières exécutions")}</h2>
            <button className={btn} onClick={loadHistory}>{tx("Actualiser")}</button>
          </div>
          <HistoryTable rows={history} onError={setErr} showTitle />
        </section>
      </div>

      {open && <ReportPanel report={open} schedOptions={options} onClose={() => setOpen(null)} onRun={loadHistory} />}
    </AppShell>
  );
}

function HistoryTable({ rows, onError, showTitle }: { rows: Execution[]; onError: (m: string) => void; showTitle?: boolean }) {
  if (!rows.length) return <p className="px-4 py-6 text-sm text-nx-mute">{tx("Aucun rapport généré pour l'instant.")}</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs uppercase tracking-wider text-nx-mute">
        <tr>
          <th className="px-4 py-2">{tx("Généré le")}</th>
          {showTitle && <th className="px-4 py-2">{tx("Rapport")}</th>}
          <th className="px-4 py-2">{tx("Paramètres")}</th><th className="px-4 py-2">{tx("Par")}</th>
          <th className="px-4 py-2">{tx("Format")}</th><th className="px-4 py-2 text-right">{tx("Taille")}</th><th className="px-4 py-2" />
        </tr>
      </thead>
      <tbody>
        {rows.map((e) => (
          <tr key={e.id} className="border-t border-nx-line">
            <td className="px-4 py-2 whitespace-nowrap">{dt(e.created_at)}</td>
            {showTitle && <td className="px-4 py-2">{e.title}{e.trigger === "schedule" && <span className="ml-2 rounded bg-nx-panel2 px-1.5 py-0.5 text-[10px] text-nx-cyan">{tx("planifié")}</span>}</td>}
            <td className="px-4 py-2 text-nx-mute">{paramsLabel(e.params)}</td>
            <td className="px-4 py-2 text-nx-mute">{e.created_by ?? "—"}</td>
            <td className="px-4 py-2">{FORMAT_LABEL[e.format]}</td>
            <td className="px-4 py-2 text-right text-nx-mute">{nf(0).format(Math.max(1, e.size_bytes / 1024))} {tx("Ko")}</td>
            <td className="px-4 py-2 text-right">
              <button className="text-nx-cyan hover:underline" onClick={() => download(e).catch((x) => onError(x.message))}>{tx("Télécharger")}</button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

type Opt = { value: string; label: string };

/** Recherche d'un lot ou d'un patient : saisie libre puis choix dans la liste des résultats. */
function EntityPicker({ kind, value, onChange }: { kind: "batch" | "patient"; value: any; onChange: (v: any) => void }) {
  const [q, setQ] = useState("");
  const [opts, setOpts] = useState<Opt[]>([]);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    const term = q.trim();
    const timer = setTimeout(() => {
      setLoading(true);
      const url = kind === "batch"
        ? `/api/v1/batches?size=30${term ? `&q=${encodeURIComponent(term)}` : "&sort=expiry_date"}`
        : `/api/v1/patients?size=30${term ? `&q=${encodeURIComponent(term)}` : ""}`;
      apiFetch<{ items: any[] }>(url)
        .then((r) => setOpts(r.items.map((it) => kind === "batch"
          ? { value: it.id, label: tx("{0} · {1} · exp. {2}{3}", it.lot_number, it.item_name ?? "Article", new Date(it.expiry_date + "T12:00:00").toLocaleDateString(locale()), it.status === "recalled" ? " · RAPPELÉ" : "") }
          : { value: it.id, label: `${it.last_name} ${it.first_name}${it.dob ? tx(" · né(e) le {0}", new Date(it.dob + "T12:00:00").toLocaleDateString(locale())) : ""}${it.phone ? ` · ${it.phone}` : ""}` })))
        .catch(() => setOpts([]))
        .finally(() => setLoading(false));
    }, 250);
    return () => clearTimeout(timer);
  }, [q, kind]);
  return (
    <div className="space-y-1">
      <input className={input} placeholder={kind === "batch" ? tx("N° de lot, article, fournisseur…") : tx("Nom, téléphone, e-mail…")}
        value={q} onChange={(e) => setQ(e.target.value)} aria-label={kind === "batch" ? tx("Rechercher un lot") : tx("Rechercher un patient")} />
      <select className={input} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}
        aria-label={kind === "batch" ? tx("Lot") : tx("Patient")}>
        <option value="">{loading ? tx("Recherche…") : opts.length ? tx("Choisir…") : tx("Aucun résultat")}</option>
        {opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

function ParamInput({ p, value, onChange, options }: { p: Param; value: any; onChange: (v: any) => void; options: Record<string, { value: string; label: string }[]> }) {
  if (p.kind === "batch" || p.kind === "patient") return <EntityPicker kind={p.kind} value={value} onChange={onChange} />;
  if (p.kind === "warehouse" || p.kind === "cash_session") {
    const opts = options[p.kind] ?? [];
    return (
      <select className={input} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">{p.kind === "warehouse" ? tx("Toutes les pharmacies") : tx("Dernière session clôturée")}</option>
        {opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    );
  }
  if (p.kind === "int") {
    return <input type="number" className={input} min={p.min ?? undefined} max={p.max ?? undefined} value={value ?? ""}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />;
  }
  return <input type="date" className={input} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} />;
}

function ReportPanel({ report, schedOptions, onClose, onRun }: { report: Report; schedOptions: Options | null; onClose: () => void; onRun: () => void }) {
  const [planning, setPlanning] = useState(false);
  const [values, setValues] = useState<Record<string, any>>(() => Object.fromEntries(report.params.map((p) => [p.name, p.default])));
  const [options, setOptions] = useState<Record<string, { value: string; label: string }[]>>({});
  const [preview, setPreview] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [history, setHistory] = useState<Execution[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const loadHistory = useCallback(() => {
    apiFetch<Execution[]>(`/api/v1/reports/${report.code}/history?limit=8`).then(setHistory).catch(() => {});
  }, [report.code]);

  const runPreview = useCallback(async (vals: Record<string, any>) => {
    setBusy("preview"); setErr(null);
    try {
      const r = await apiFetch<{ result: Result }>(`/api/v1/reports/${report.code}/preview`, { method: "POST", body: JSON.stringify({ params: vals }) });
      setPreview(r.result);
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); setPreview(null); } finally { setBusy(null); }
  }, [report.code]);

  useEffect(() => {
    loadHistory();
    if (report.params.every((p) => !p.required || p.default != null)) {
      runPreview(Object.fromEntries(report.params.map((p) => [p.name, p.default])));
    }
    if (report.params.some((p) => p.kind === "warehouse")) {
      apiFetch<{ items: { id: string; name: string }[] }>("/api/v1/warehouses?size=200")
        .then((r) => setOptions((o) => ({ ...o, warehouse: r.items.map((w) => ({ value: w.id, label: w.name })) }))).catch(() => {});
    }
    if (report.params.some((p) => p.kind === "cash_session")) {
      apiFetch<{ items: { id: string; register_name: string | null; opened_at: string; status: string; opened_by_name: string | null }[] }>("/api/v1/cash/sessions?size=50")
        .then((r) => setOptions((o) => ({
          ...o, cash_session: r.items.map((s) => ({
            value: s.id,
            label: `${s.register_name ?? tx("Caisse")} · ${new Date(s.opened_at).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" })} · ${s.opened_by_name ?? ""}${s.status === "open" ? " (ouverte)" : ""}`,
          })),
        }))).catch(() => {});
    }
  }, [report, loadHistory, runPreview]);

  const missing = report.params.some((p) => p.required && !values[p.name]);
  const requiredKey = report.params.filter((p) => p.required).map((p) => values[p.name] ?? "").join("|");
  useEffect(() => {
    // Rapport sur un lot ou un patient : l'aperçu se calcule dès que le choix est fait
    if (requiredKey && !report.params.some((p) => p.required && !values[p.name])) runPreview(values);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requiredKey]);

  async function generate(format: string) {
    setBusy(format); setErr(null);
    try {
      const ex = await apiFetch<Execution>(`/api/v1/reports/${report.code}/run`, { method: "POST", body: JSON.stringify({ format, params: values }) });
      await download(ex);
      loadHistory(); onRun();
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); } finally { setBusy(null); }
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/50" onClick={onClose}>
      <aside className="nx-app flex h-full w-full max-w-5xl flex-col overflow-hidden border-l border-nx-line bg-nx-bg text-nx-ink shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-4 border-b border-nx-line px-6 py-4">
          <div>
            <div className={`text-[11px] uppercase tracking-[0.2em] ${CAT_STYLE[report.category]?.split(" ")[0]}`}>{report.category_label} · {report.frequency}</div>
            <h2 className="text-2xl font-semibold">{report.title}</h2>
            <p className="text-sm text-nx-mute">{report.audience}</p>
          </div>
          <button className={btn} onClick={onClose} aria-label={tx("Fermer")}>{tx("Fermer")}</button>
        </div>

        <div className="flex flex-wrap items-end gap-3 border-b border-nx-line px-6 py-4">
          {report.params.map((p) => (
            <label key={p.name} className="w-56 text-xs text-nx-mute">
              {p.label}
              <div className="mt-1"><ParamInput p={p} value={values[p.name]} options={options} onChange={(v) => setValues((s) => ({ ...s, [p.name]: v }))} /></div>
            </label>
          ))}
          <button className={btn} disabled={!!busy || missing} onClick={() => runPreview(values)}>{busy === "preview" ? tx("Calcul…") : tx("Actualiser l'aperçu")}</button>
          <div className="ml-auto flex gap-2">
            {schedOptions?.can_schedule && report.schedulable !== false && (
              <button className={btn} onClick={() => setPlanning((v) => !v)}>{planning ? tx("Masquer la planification") : tx("Planifier l'envoi…")}</button>
            )}
            {report.formats.map((f) => (
              <button key={f} className={f === "pdf" ? btnMain : btn} disabled={!!busy || missing} onClick={() => generate(f)}>
                {busy === f ? tx("Génération…") : `${FORMAT_LABEL[f]} ↓`}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {planning && schedOptions && (
            <ScheduleForm report={report} options={schedOptions} values={values}
              onDone={(msg) => { setPlanning(false); setNotice(msg); onRun(); }} />
          )}
          {notice && <div className="rounded border border-nx-ok/40 bg-nx-ok/10 p-3 text-sm text-nx-ok">{notice}</div>}
          {err && <div className="rounded border border-nx-hot/50 bg-nx-hot/10 p-3 text-sm text-nx-hot">{err}</div>}
          {!preview && !err && missing && (
            <p className="text-sm text-nx-mute">
              {tx("Choisissez")} {report.params.filter((p) => p.required && !values[p.name]).map((p) => p.label.toLowerCase()).join(tx(" et "))} {tx("pour afficher l'aperçu.")}
            </p>
          )}
          {!preview && !err && !missing && <p className="text-sm text-nx-mute">{tx("Calcul de l'aperçu…")}</p>}
          {preview && <Preview r={preview} />}
          <section>
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wider text-nx-mute">{tx("Historique de ce rapport")}</h3>
            <div className="rounded-lg border border-nx-line bg-nx-panel"><HistoryTable rows={history} onError={setErr} /></div>
          </section>
        </div>
      </aside>
    </div>
  );
}

function Preview({ r }: { r: Result }) {
  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-lg font-semibold">{r.title}</h3>
        <p className="text-sm text-nx-mute">{r.subtitle}</p>
      </div>
      {r.kpis.length > 0 && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {r.kpis.map((k) => (
            <div key={k.label} className="rounded-lg border border-nx-line bg-nx-panel p-3">
              <div className="text-xs text-nx-mute">{k.label}</div>
              <div className={`mt-1 text-xl font-semibold tabular-nums ${TONE[k.tone ?? ""] ?? ""}`}>{fmt(k.value, k.kind)}</div>
              {k.hint && <div className="mt-0.5 text-[11px] text-nx-mute">{k.hint}</div>}
            </div>
          ))}
        </div>
      )}
      {r.sections.map((s) => <SectionTable key={s.title} s={s} />)}
      {r.notes.length > 0 && <ul className="space-y-1 text-xs italic text-nx-mute">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      {r.signatures.length > 0 && (
        <p className="text-xs text-nx-mute">{tx("Le PDF comporte un cadre de signatures :")} {r.signatures.join(", ")}.</p>
      )}
    </div>
  );
}

function SectionTable({ s }: { s: Section }) {
  const [all, setAll] = useState(false);
  const LIMIT = 15;
  const rows = all ? s.rows : s.rows.slice(0, LIMIT);
  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h4 className="font-semibold text-nx-cyan">{s.title}</h4>
        {!s.in_pdf && <span className="text-[11px] text-nx-mute">{tx("Excel et CSV uniquement")}</span>}
      </div>
      {s.rows.length === 0 ? <p className="text-sm text-nx-mute">{tx("Aucune donnée sur la période.")}</p> : (
        <div className="overflow-x-auto rounded-lg border border-nx-line">
          <table className="w-full text-sm">
            <thead className="bg-nx-panel2 text-xs text-nx-mute">
              <tr>{s.columns.map((c) => <th key={c.key} className={`px-3 py-2 font-medium ${NUMERIC.has(c.kind) ? "text-right" : "text-left"}`}>{c.label}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className="border-t border-nx-line">
                  {s.columns.map((c) => <td key={c.key} className={`px-3 py-1.5 ${NUMERIC.has(c.kind) ? "text-right tabular-nums" : ""}`}>{fmt(row[c.key], c.kind)}</td>)}
                </tr>
              ))}
              {s.totals && (
                <tr className="border-t-2 border-nx-line font-semibold">
                  {s.columns.map((c) => <td key={c.key} className={`px-3 py-1.5 ${NUMERIC.has(c.kind) ? "text-right tabular-nums" : ""}`}>{c.key in s.totals! ? fmt(s.totals![c.key], c.kind) : ""}</td>)}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {s.rows.length > LIMIT && (
        <button className="mt-2 text-sm text-nx-cyan hover:underline" onClick={() => setAll(!all)}>
          {all ? tx("Réduire") : tx("Afficher les {0} lignes", s.rows.length)}
        </button>
      )}
      {s.note && <p className="mt-1 text-xs italic text-nx-mute">{s.note}</p>}
    </section>
  );
}

function ScheduleForm({ report, options, values, onDone }: { report: Report; options: Options; values: Record<string, any>; onDone: (msg: string) => void }) {
  const sug = SUGGEST[report.code] ?? DEFAULT_SUGGEST;
  const hasPeriod = report.params.some((p) => ["date", "date_from", "date_to"].includes(p.kind));
  const [f, setF] = useState({
    name: report.title, format: report.formats[0], period: sug.period, frequency: sug.frequency,
    time: `${String(sug.hour).padStart(2, "0")}:00`, weekday: sug.weekday ?? 0, day_of_month: sug.day_of_month ?? 1,
    emails: "", numbers: "",
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string, v: any) => setF((s) => ({ ...s, [k]: v }));
  const fixed = Object.fromEntries(report.params.filter((p) => p.kind === "warehouse" || p.kind === "int").map((p) => [p.name, values[p.name]]));

  async function save() {
    setBusy(true); setErr(null);
    const [hour, minute] = f.time.split(":").map(Number);
    try {
      const s = await apiFetch<Schedule>("/api/v1/reports/schedules", {
        method: "POST", body: JSON.stringify({
          report_code: report.code, name: f.name, format: f.format, period: hasPeriod ? f.period : null, params: fixed,
          frequency: f.frequency, hour, minute, weekday: f.frequency === "weekly" ? Number(f.weekday) : null,
          day_of_month: f.frequency === "monthly" ? Number(f.day_of_month) : null,
          emails: splitList(f.emails), whatsapp_numbers: splitList(f.numbers),
        }),
      });
      onDone(tx("Planification enregistrée : {0}. Prochain envoi le {1}.", s.when.toLowerCase(), dt(s.next_run_at)));
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); } finally { setBusy(false); }
  }

  return (
    <section className="space-y-4 rounded-lg border border-nx-cyan/40 bg-nx-panel p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">{tx("Envoi automatique")}</h3>
        <span className="text-xs text-nx-mute">{tx("Heures d'Haïti · le rapport est calculé au moment de l'envoi, avec vos droits")}</span>
      </div>
      {options.email_mode === "demo" && (
        <p className="rounded border border-nx-amber/40 bg-nx-amber/10 p-2 text-xs text-nx-amber">
          {tx("Mode démonstration : aucun serveur d'e-mail n'est configuré (SMTP_HOST) et le canal WhatsApp est en démo. Les envois sont enregistrés comme « simulés ».")}
        </p>
      )}
      <div className="grid gap-3 md:grid-cols-4">
        <label className="text-xs text-nx-mute md:col-span-2">{tx("Nom")}<input className={`${input} mt-1`} value={f.name} onChange={(e) => set("name", e.target.value)} /></label>
        <label className="text-xs text-nx-mute">{tx("Format")}
          <select className={`${input} mt-1`} value={f.format} onChange={(e) => set("format", e.target.value)}>
            {report.formats.map((x) => <option key={x} value={x}>{FORMAT_LABEL[x]}</option>)}
          </select>
        </label>
        {hasPeriod && (
          <label className="text-xs text-nx-mute">{tx("Période couverte")}
            <select className={`${input} mt-1`} value={f.period} onChange={(e) => set("period", e.target.value)}>
              {Object.entries(options.periods).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        )}
        <label className="text-xs text-nx-mute">{tx("Fréquence")}
          <select className={`${input} mt-1`} value={f.frequency} onChange={(e) => set("frequency", e.target.value)}>
            {Object.entries(options.frequencies).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        {f.frequency === "weekly" && (
          <label className="text-xs text-nx-mute">{tx("Jour")}
            <select className={`${input} mt-1`} value={f.weekday} onChange={(e) => set("weekday", e.target.value)}>
              {options.weekdays.map((d, i) => <option key={d} value={i}>{d}</option>)}
            </select>
          </label>
        )}
        {f.frequency === "monthly" && (
          <label className="text-xs text-nx-mute">{tx("Jour du mois")}
            <select className={`${input} mt-1`} value={f.day_of_month} onChange={(e) => set("day_of_month", e.target.value)}>
              {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </label>
        )}
        <label className="text-xs text-nx-mute">{tx("Heure")}<input type="time" className={`${input} mt-1`} value={f.time} onChange={(e) => set("time", e.target.value)} /></label>
        <label className="text-xs text-nx-mute md:col-span-2">{tx("E-mails (séparés par des virgules)")}
          <textarea rows={2} className={`${input} mt-1`} placeholder={tx("direction@pharmacie.ht, comptable@cabinet.ht")} value={f.emails} onChange={(e) => set("emails", e.target.value)} />
        </label>
        <label className="text-xs text-nx-mute md:col-span-2">{tx("Numéros WhatsApp (format international)")}
          <textarea rows={2} className={`${input} mt-1`} placeholder="+509 37 00 00 00" value={f.numbers} onChange={(e) => set("numbers", e.target.value)} />
        </label>
      </div>
      {err && <p className="text-sm text-nx-hot">{err}</p>}
      <div className="flex justify-end"><button className={btnMain} disabled={busy} onClick={save}>{busy ? tx("Enregistrement…") : tx("Enregistrer la planification")}</button></div>
    </section>
  );
}

function Schedules({ rows, options, reload, onError }: { rows: Schedule[]; options: Options | null; reload: () => void; onError: (m: string) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const loadDeliveries = useCallback(() => {
    apiFetch<Delivery[]>("/api/v1/reports/deliveries?limit=8").then(setDeliveries).catch(() => {});
  }, []);
  useEffect(() => { loadDeliveries(); }, [loadDeliveries, rows]);

  async function act(id: string, fn: () => Promise<any>) {
    setBusy(id);
    try { await fn(); reload(); } catch (e: any) { onError(e?.message ?? tx("Erreur")); } finally { setBusy(null); }
  }
  return (
    <section className="rounded-lg border border-nx-line bg-nx-panel">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-nx-line px-4 py-3">
        <div>
          <h2 className="font-semibold">{tx("Envois planifiés")}</h2>
          <p className="text-xs text-nx-mute">{tx("Ouvrez un rapport puis « Planifier l'envoi… » pour en ajouter un.")}</p>
        </div>
        {options && (
          <span className={`text-xs ${options.email_mode === "smtp" ? "text-nx-ok" : "text-nx-amber"}`}>
            {options.email_mode === "smtp" ? tx("● E-mail configuré") : tx("● E-mail en mode démo (SMTP non configuré)")}
            {!options.scheduler_enabled && tx(" · boucle désactivée (cron)")}
          </span>
        )}
      </div>
      {rows.length === 0 ? <p className="px-4 py-6 text-sm text-nx-mute">{tx("Aucun envoi planifié.")}</p> : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wider text-nx-mute">
            <tr>
              <th className="px-4 py-2">{tx("Rapport")}</th><th className="px-4 py-2">{tx("Quand")}</th><th className="px-4 py-2">{tx("Destinataires")}</th>
              <th className="px-4 py-2">{tx("Prochain envoi")}</th><th className="px-4 py-2">{tx("Dernier envoi")}</th><th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id} className={`border-t border-nx-line align-top ${s.is_active ? "" : "opacity-60"}`}>
                <td className="px-4 py-2">
                  <div className="font-medium">{s.name}</div>
                  <div className="text-xs text-nx-mute">{s.report_title} · {FORMAT_LABEL[s.format]}{s.period_label ? ` · ${s.period_label}` : ""}</div>
                </td>
                <td className="px-4 py-2">{s.when}{!s.is_active && <div className="text-xs text-nx-amber">{tx("En pause")}</div>}</td>
                <td className="px-4 py-2 text-xs">
                  {s.emails.map((e) => <div key={e}>✉ {e}</div>)}
                  {s.whatsapp_numbers.map((n) => <div key={n}>☏ {n}</div>)}
                </td>
                <td className="px-4 py-2 whitespace-nowrap">{s.is_active ? dt(s.next_run_at) : "—"}</td>
                <td className="px-4 py-2">
                  {s.last_status ? <span className={STATUS[s.last_status]?.cls}>{STATUS[s.last_status]?.label}</span> : <span className="text-nx-mute">{tx("Jamais")}</span>}
                  {s.last_run_at && <div className="text-xs text-nx-mute">{dt(s.last_run_at)}</div>}
                  {s.last_error && <div className="max-w-xs text-xs text-nx-hot">{s.last_error}</div>}
                </td>
                <td className="px-4 py-2 text-right whitespace-nowrap">
                  <button className="text-nx-cyan hover:underline disabled:opacity-40" disabled={busy === s.id}
                    onClick={() => act(s.id, () => apiFetch(`/api/v1/reports/schedules/${s.id}/run-now`, { method: "POST" }))}>{tx("Envoyer maintenant")}</button>
                  <button className="ml-3 text-nx-mute hover:text-nx-ink disabled:opacity-40" disabled={busy === s.id}
                    onClick={() => act(s.id, () => apiFetch(`/api/v1/reports/schedules/${s.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !s.is_active }) }))}>
                    {s.is_active ? tx("Pause") : tx("Réactiver")}
                  </button>
                  <button className="ml-3 text-nx-hot hover:underline disabled:opacity-40" disabled={busy === s.id}
                    onClick={() => act(s.id, () => apiFetch(`/api/v1/reports/schedules/${s.id}`, { method: "DELETE" }))}>{tx("Supprimer")}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {deliveries.length > 0 && (
        <div className="border-t border-nx-line px-4 py-3">
          <h3 className="mb-2 text-xs uppercase tracking-wider text-nx-mute">{tx("Derniers envois")}</h3>
          <ul className="space-y-1 text-xs">
            {deliveries.map((d) => (
              <li key={d.id} className="flex flex-wrap gap-x-3">
                <span className="text-nx-mute">{dt(d.created_at)}</span>
                <span>{d.title}</span>
                <span className="text-nx-mute">{d.channel === "email" ? "✉" : "☏"} {d.recipient}</span>
                <span className={STATUS[d.status]?.cls}>{STATUS[d.status]?.label ?? d.status}</span>
                {d.error && <span className="text-nx-hot">{d.error}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
