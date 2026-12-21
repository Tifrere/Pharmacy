"use client";
import { tx, locale } from "@/lib/i18n";
/* Petits éléments partagés des écrans d'intelligence (optimisation, réseau, rentabilité, simulation, modèles). */

const nf = (d = 0) => new Intl.NumberFormat(locale(), { minimumFractionDigits: 0, maximumFractionDigits: d });
export const num = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "—" : nf(d).format(v));
export const htg = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${nf(0).format(Math.abs(v) < 0.5 ? 0 : v)} HTG`);
export const htgk = (v: number) => (Math.abs(v) >= 1_000_000 ? `${nf(1).format(v / 1_000_000)} M HTG` : Math.abs(v) >= 10_000 ? tx("{0} k HTG", nf(0).format(v / 1000)) : htg(v));
export const pct = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "—" : `${nf(d).format(v)} %`);
export const signed = (v: number) => `${v > 0 ? "+" : ""}${htgk(v)}`;

export const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
export const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";
export const input = "rounded border border-nx-line bg-nx-bg px-2 py-1.5 text-sm outline-none focus:border-nx-cyan";

export function Header({ section, title, sub, right }: { section: string; title: string; sub?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{section}</div>
        <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
        {sub && <p className="text-sm text-nx-mute">{sub}</p>}
      </div>
      {right && <div className="flex flex-wrap gap-2">{right}</div>}
    </header>
  );
}

export function Tile({ label, value, sub, tone }: { label: string; value: string; sub?: React.ReactNode; tone?: "hot" | "amber" | "ok" }) {
  const c = tone === "hot" ? "text-nx-hot" : tone === "amber" ? "text-nx-amber" : tone === "ok" ? "text-nx-ok" : "";
  return (
    <div className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <div className="text-xs uppercase tracking-wide text-nx-mute">{label}</div>
      <div className={`mt-2 text-2xl font-semibold tabular-nums ${c}`}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-nx-mute">{sub}</div>}
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "error" | "ok" | "warn"; children: React.ReactNode }) {
  const c = kind === "error" ? "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" : kind === "ok" ? "border-nx-ok/40 bg-nx-ok/10 text-nx-ok"
    : kind === "warn" ? "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" : "border-nx-line bg-nx-panel text-nx-mute";
  return <div className={`rounded-lg border px-4 py-2 text-sm ${c}`}>{children}</div>;
}

export function Pill({ children, cls = "border-nx-line text-nx-mute", title }: { children: React.ReactNode; cls?: string; title?: string }) {
  return <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] ${cls}`}>{children}</span>;
}

export function Tabs<T extends string>({ value, options, onChange, label }: { value: T; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="flex flex-wrap rounded-lg border border-nx-line p-1 text-sm" role="tablist" aria-label={label}>
      {options.map(([k, l]) => (
        <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)}
                className={`rounded px-3 py-1.5 ${value === k ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>{l}</button>
      ))}
    </div>
  );
}

export const Page = ({ children }: { children: React.ReactNode }) => (
  <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">{children}</div>
);
