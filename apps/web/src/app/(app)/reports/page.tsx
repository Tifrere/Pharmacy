"use client";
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
};
type Catalog = { categories: Record<string, string>; reports: Report[] };
type Col = { key: string; label: string; kind: string; align: string | null };
type Section = { title: string; columns: Col[]; rows: Record<string, any>[]; note: string | null; totals: Record<string, any> | null; in_pdf: boolean };
type Kpi = { label: string; value: any; kind: string; hint: string | null; tone: string | null };
type Result = { title: string; subtitle: string; kpis: Kpi[]; sections: Section[]; notes: string[]; signatures: string[] };
type Execution = {
  id: string; report_code: string; title: string; params: Record<string, any>; format: string; status: string;
  file_name: string; size_bytes: number; summary: { subtitle?: string }; duration_ms: number; created_at: string; created_by: string | null;
};

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const nf = (d: number) => new Intl.NumberFormat("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
function fmt(v: any, kind: string): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v !== "number") {
    if (kind === "date" && /^\d{4}-\d{2}-\d{2}/.test(v)) return new Date(v.slice(0, 10) + "T12:00:00").toLocaleDateString("fr-FR");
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
const FORMAT_LABEL: Record<string, string> = { pdf: "PDF", xlsx: "Excel", csv: "CSV", json: "JSON" };
const CAT_STYLE: Record<string, string> = {
  operational: "text-nx-cyan border-nx-cyan/40",
  management: "text-nx-ok border-nx-ok/40",
  strategic: "text-nx-amber border-nx-amber/40",
  compliance: "text-nx-hot border-nx-hot/40",
};
const TONE: Record<string, string> = { ok: "text-nx-ok", warn: "text-nx-amber", bad: "text-nx-hot" };
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";
const input = "w-full rounded border border-nx-line bg-nx-panel2 px-2 py-1.5 text-sm text-nx-ink focus:border-nx-cyan focus:outline-none";

async function download(ex: Execution) {
  const token = await getFreshToken();
  const r = await fetch(`${API}/api/v1/reports/executions/${ex.id}/download`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!r.ok) throw new Error(`Téléchargement impossible (HTTP ${r.status})`);
  downloadBlob(await r.blob(), ex.file_name);
}

function paramsLabel(p: Record<string, any>): string {
  const parts: string[] = [];
  if (p.date) parts.push(fmt(p.date, "date"));
  if (p.as_of) parts.push(`au ${fmt(p.as_of, "date")}`);
  if (p.date_from && p.date_to) parts.push(`${fmt(p.date_from, "date")} → ${fmt(p.date_to, "date")}`);
  if (p.horizon_days) parts.push(`${p.horizon_days} j`);
  if (p.warehouse_id) parts.push("1 entrepôt");
  if (p.session_id) parts.push("session choisie");
  return parts.join(" · ") || "paramètres par défaut";
}

export default function ReportsPage() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [history, setHistory] = useState<Execution[]>([]);
  const [cat, setCat] = useState<string>("all");
  const [q, setQ] = useState("");
  const [showPlanned, setShowPlanned] = useState(true);
  const [open, setOpen] = useState<Report | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadHistory = useCallback(() => {
    apiFetch<Execution[]>("/api/v1/reports/executions?limit=12").then(setHistory).catch(() => {});
  }, []);
  useEffect(() => {
    apiFetch<Catalog>("/api/v1/reports").then(setCatalog).catch((e) => setErr(e?.message ?? "Erreur"));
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
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">Pilotage</div>
            <h1 className="text-3xl font-semibold tracking-tight">Rapports</h1>
            <p className="text-sm text-nx-mute">
              {counts.available} rapports disponibles · {counts.planned} prévus · PDF, Excel, CSV et JSON, archivés dans l&apos;historique
            </p>
          </div>
          <div className="flex gap-2 text-sm">
            <Link href="/reports/stockouts" className={btn}>Écran ruptures</Link>
            <Link href="/reports/expiring" className={btn}>Écran péremptions</Link>
          </div>
        </header>

        {err && <div className="rounded border border-nx-hot/50 bg-nx-hot/10 p-3 text-sm text-nx-hot">{err}</div>}

        <div className="flex flex-wrap items-center gap-2">
          {[["all", "Tous"], ...Object.entries(catalog?.categories ?? {})].map(([k, label]) => (
            <button key={k} onClick={() => setCat(k)}
              className={`rounded-full border px-3 py-1 text-sm ${cat === k ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line text-nx-mute hover:text-nx-ink"}`}>
              {label}
            </button>
          ))}
          <input className="ml-auto w-56 rounded border border-nx-line bg-nx-panel2 px-3 py-1.5 text-sm focus:border-nx-cyan focus:outline-none"
            placeholder="Rechercher un rapport…" value={q} onChange={(e) => setQ(e.target.value)} />
          <label className="flex items-center gap-2 text-sm text-nx-mute">
            <input type="checkbox" checked={showPlanned} onChange={(e) => setShowPlanned(e.target.checked)} /> Afficher les rapports prévus
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {reports.map((r) => (
            <button key={r.code} disabled={!r.available || !r.allowed} onClick={() => setOpen(r)}
              className={`group flex flex-col rounded-lg border bg-nx-panel p-4 text-left transition ${r.available && r.allowed ? "border-nx-line hover:border-nx-cyan" : "border-dashed border-nx-line opacity-60"}`}>
              <div className="flex items-start justify-between gap-2">
                <span className={`rounded border px-2 py-0.5 text-[11px] uppercase tracking-wider ${CAT_STYLE[r.category]}`}>{r.category_label}</span>
                {!r.available ? <span className="text-xs text-nx-mute">Prévu</span>
                  : !r.allowed ? <span className="text-xs text-nx-amber">Accès restreint</span>
                  : <span className="text-xs text-nx-ok">● Disponible</span>}
              </div>
              <h2 className="mt-3 text-lg font-semibold group-hover:text-nx-cyan">{r.title}</h2>
              <p className="mt-1 flex-1 text-sm text-nx-mute">{r.description}</p>
              <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                <dt className="text-nx-mute">Fréquence</dt><dd>{r.frequency}</dd>
                <dt className="text-nx-mute">Pour</dt><dd>{r.audience}</dd>
              </dl>
              <div className="mt-3 flex gap-1.5">
                {r.formats.map((f) => <span key={f} className="rounded bg-nx-panel2 px-1.5 py-0.5 text-[11px] text-nx-mute">{FORMAT_LABEL[f]}</span>)}
              </div>
            </button>
          ))}
          {catalog && reports.length === 0 && <p className="text-sm text-nx-mute">Aucun rapport ne correspond.</p>}
        </div>

        <section className="rounded-lg border border-nx-line bg-nx-panel">
          <div className="flex items-center justify-between border-b border-nx-line px-4 py-3">
            <h2 className="font-semibold">Dernières exécutions</h2>
            <button className={btn} onClick={loadHistory}>Actualiser</button>
          </div>
          <HistoryTable rows={history} onError={setErr} showTitle />
        </section>
      </div>

      {open && <ReportPanel report={open} onClose={() => setOpen(null)} onRun={loadHistory} />}
    </AppShell>
  );
}

function HistoryTable({ rows, onError, showTitle }: { rows: Execution[]; onError: (m: string) => void; showTitle?: boolean }) {
  if (!rows.length) return <p className="px-4 py-6 text-sm text-nx-mute">Aucun rapport généré pour l&apos;instant.</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs uppercase tracking-wider text-nx-mute">
        <tr>
          <th className="px-4 py-2">Généré le</th>
          {showTitle && <th className="px-4 py-2">Rapport</th>}
          <th className="px-4 py-2">Paramètres</th><th className="px-4 py-2">Par</th>
          <th className="px-4 py-2">Format</th><th className="px-4 py-2 text-right">Taille</th><th className="px-4 py-2" />
        </tr>
      </thead>
      <tbody>
        {rows.map((e) => (
          <tr key={e.id} className="border-t border-nx-line">
            <td className="px-4 py-2 whitespace-nowrap">{new Date(e.created_at).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}</td>
            {showTitle && <td className="px-4 py-2">{e.title}</td>}
            <td className="px-4 py-2 text-nx-mute">{paramsLabel(e.params)}</td>
            <td className="px-4 py-2 text-nx-mute">{e.created_by ?? "—"}</td>
            <td className="px-4 py-2">{FORMAT_LABEL[e.format]}</td>
            <td className="px-4 py-2 text-right text-nx-mute">{nf(0).format(Math.max(1, e.size_bytes / 1024))} Ko</td>
            <td className="px-4 py-2 text-right">
              <button className="text-nx-cyan hover:underline" onClick={() => download(e).catch((x) => onError(x.message))}>Télécharger</button>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ParamInput({ p, value, onChange, options }: { p: Param; value: any; onChange: (v: any) => void; options: Record<string, { value: string; label: string }[]> }) {
  if (p.kind === "warehouse" || p.kind === "cash_session") {
    const opts = options[p.kind] ?? [];
    return (
      <select className={input} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">{p.kind === "warehouse" ? "Toutes les pharmacies" : "Dernière session clôturée"}</option>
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

function ReportPanel({ report, onClose, onRun }: { report: Report; onClose: () => void; onRun: () => void }) {
  const [values, setValues] = useState<Record<string, any>>(() => Object.fromEntries(report.params.map((p) => [p.name, p.default])));
  const [options, setOptions] = useState<Record<string, { value: string; label: string }[]>>({});
  const [preview, setPreview] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [history, setHistory] = useState<Execution[]>([]);

  const loadHistory = useCallback(() => {
    apiFetch<Execution[]>(`/api/v1/reports/${report.code}/history?limit=8`).then(setHistory).catch(() => {});
  }, [report.code]);

  const runPreview = useCallback(async (vals: Record<string, any>) => {
    setBusy("preview"); setErr(null);
    try {
      const r = await apiFetch<{ result: Result }>(`/api/v1/reports/${report.code}/preview`, { method: "POST", body: JSON.stringify({ params: vals }) });
      setPreview(r.result);
    } catch (e: any) { setErr(e?.message ?? "Erreur"); setPreview(null); } finally { setBusy(null); }
  }, [report.code]);

  useEffect(() => {
    loadHistory();
    runPreview(Object.fromEntries(report.params.map((p) => [p.name, p.default])));
    if (report.params.some((p) => p.kind === "warehouse")) {
      apiFetch<{ items: { id: string; name: string }[] }>("/api/v1/warehouses?size=200")
        .then((r) => setOptions((o) => ({ ...o, warehouse: r.items.map((w) => ({ value: w.id, label: w.name })) }))).catch(() => {});
    }
    if (report.params.some((p) => p.kind === "cash_session")) {
      apiFetch<{ items: { id: string; register_name: string | null; opened_at: string; status: string; opened_by_name: string | null }[] }>("/api/v1/cash/sessions?size=50")
        .then((r) => setOptions((o) => ({
          ...o, cash_session: r.items.map((s) => ({
            value: s.id,
            label: `${s.register_name ?? "Caisse"} · ${new Date(s.opened_at).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })} · ${s.opened_by_name ?? ""}${s.status === "open" ? " (ouverte)" : ""}`,
          })),
        }))).catch(() => {});
    }
  }, [report, loadHistory, runPreview]);

  async function generate(format: string) {
    setBusy(format); setErr(null);
    try {
      const ex = await apiFetch<Execution>(`/api/v1/reports/${report.code}/run`, { method: "POST", body: JSON.stringify({ format, params: values }) });
      await download(ex);
      loadHistory(); onRun();
    } catch (e: any) { setErr(e?.message ?? "Erreur"); } finally { setBusy(null); }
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
          <button className={btn} onClick={onClose} aria-label="Fermer">Fermer</button>
        </div>

        <div className="flex flex-wrap items-end gap-3 border-b border-nx-line px-6 py-4">
          {report.params.map((p) => (
            <label key={p.name} className="w-56 text-xs text-nx-mute">
              {p.label}
              <div className="mt-1"><ParamInput p={p} value={values[p.name]} options={options} onChange={(v) => setValues((s) => ({ ...s, [p.name]: v }))} /></div>
            </label>
          ))}
          <button className={btn} disabled={!!busy} onClick={() => runPreview(values)}>{busy === "preview" ? "Calcul…" : "Actualiser l'aperçu"}</button>
          <div className="ml-auto flex gap-2">
            {report.formats.map((f) => (
              <button key={f} className={f === "pdf" ? btnMain : btn} disabled={!!busy} onClick={() => generate(f)}>
                {busy === f ? "Génération…" : `${FORMAT_LABEL[f]} ↓`}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {err && <div className="rounded border border-nx-hot/50 bg-nx-hot/10 p-3 text-sm text-nx-hot">{err}</div>}
          {!preview && !err && <p className="text-sm text-nx-mute">Calcul de l&apos;aperçu…</p>}
          {preview && <Preview r={preview} />}
          <section>
            <h3 className="mb-2 text-sm font-semibold uppercase tracking-wider text-nx-mute">Historique de ce rapport</h3>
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
        <p className="text-xs text-nx-mute">Le PDF comporte un cadre de signatures : {r.signatures.join(", ")}.</p>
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
        {!s.in_pdf && <span className="text-[11px] text-nx-mute">Excel et CSV uniquement</span>}
      </div>
      {s.rows.length === 0 ? <p className="text-sm text-nx-mute">Aucune donnée sur la période.</p> : (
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
          {all ? "Réduire" : `Afficher les ${s.rows.length} lignes`}
        </button>
      )}
      {s.note && <p className="mt-1 text-xs italic text-nx-mute">{s.note}</p>}
    </section>
  );
}
