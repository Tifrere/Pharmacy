"use client";
import { tx } from "@/lib/i18n";
import Link from "next/link";
import { useState } from "react";
import type { Dict } from "@/lib/dashboard/i18n";
import type { Overview } from "@/lib/dashboard/types";
import { num, pct } from "@/lib/dashboard/format";
import { Sparkline } from "./charts";

export function Panel({
  title,
  right,
  children,
  className = "",
}: {
  title: string;
  right?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`relative overflow-hidden rounded-xl border border-nx-line bg-gradient-to-b from-nx-panel2 to-nx-panel p-4 ${className}`}
    >
      <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-nx-cyan/60 to-transparent" />
      <header className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-xs font-semibold uppercase tracking-[0.18em] text-nx-mute">{title}</h2>
        {right}
      </header>
      {children}
    </section>
  );
}

export function KpiCard({
  label,
  value,
  sub,
  delta,
  deltaLabel,
  spark,
  tone = "cyan",
  href,
}: {
  label: string;
  value: string;
  sub?: string;
  delta?: number | null;
  deltaLabel?: string;
  spark?: number[];
  tone?: "cyan" | "hot";
  href?: string;
}) {
  const body = (
    <div
      className={`group relative h-full overflow-hidden rounded-xl border bg-nx-panel p-4 transition ${
        tone === "hot" ? "border-nx-hot/40 hover:shadow-hot" : "border-nx-line hover:shadow-glow"
      }`}
    >
      <div className="text-xs uppercase tracking-[0.14em] text-nx-mute">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${tone === "hot" ? "text-nx-hot" : "text-nx-ink"}`}>
        {value}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-nx-mute">
        {delta !== undefined && (
          <span className={delta === null ? "" : delta >= 0 ? "text-nx-ok" : "text-nx-hot"}>
            {delta === null ? "—" : `${delta >= 0 ? "▲" : "▼"} ${pct(Math.abs(delta))}`}
          </span>
        )}
        {deltaLabel && <span>{deltaLabel}</span>}
        {sub && <span>{sub}</span>}
      </div>
      {spark && (
        <div className="mt-2">
          <Sparkline values={spark} />
        </div>
      )}
    </div>
  );
  return href ? (
    <Link href={href} className="block h-full focus:outline-none focus-visible:ring-2 focus-visible:ring-nx-cyan rounded-xl">
      {body}
    </Link>
  ) : (
    body
  );
}

const LEVEL_STYLE = {
  critical: { dot: "bg-nx-hot", text: "text-nx-hot", icon: "⛔" },
  high: { dot: "bg-nx-amber", text: "text-nx-amber", icon: "⚠" },
  medium: { dot: "bg-nx-cyan", text: "text-nx-cyan", icon: "◆" },
  info: { dot: "bg-nx-mute", text: "text-nx-mute", icon: "ℹ" },
} as const;

export function AlertsPanel({ alerts, t }: { alerts: Overview["alerts"]; t: Dict }) {
  return (
    <Panel title={t.alerts} right={<span className="text-xs text-nx-mute">{alerts.length}</span>}>
      {alerts.length === 0 ? (
        <p className="text-sm text-nx-ok">✓ {t.noAlerts}</p>
      ) : (
        <ul className="space-y-2">
          {alerts.map((a) => {
            const s = LEVEL_STYLE[a.level];
            return (
              <li key={a.key}>
                <Link
                  href={a.href}
                  className="flex items-center gap-3 rounded-lg border border-nx-line bg-nx-bg/60 px-3 py-2 text-sm transition hover:border-nx-cyan/50"
                >
                  <span className={`h-2 w-2 shrink-0 rounded-full ${s.dot} ${a.level === "critical" ? "animate-pulseDot" : ""}`} />
                  <span className="w-10 text-right text-lg font-semibold tabular-nums text-nx-ink">{a.count}</span>
                  <span className="flex-1 text-nx-ink/90">{t.alert[a.key]}</span>
                  <span className={`text-[10px] uppercase tracking-wider ${s.text}`}>
                    <span aria-hidden>{s.icon} </span>
                    {t.level[a.level]}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

export function TopProducts({
  items,
  t,
  fmt,
}: {
  items: Overview["top_products"];
  t: Dict;
  fmt: (v: number) => string;
}) {
  const max = Math.max(...items.map((i) => i.revenue), 1);
  return (
    <Panel title={t.top}>
      {items.length === 0 ? (
        <p className="text-sm text-nx-mute">{t.empty}</p>
      ) : (
        <ol className="space-y-2.5">
          {items.map((p, i) => (
            <li key={p.item_id} className="text-sm">
              <div className="flex items-baseline gap-2">
                <span className="w-4 text-xs text-nx-mute tabular-nums">{i + 1}</span>
                <span className="flex-1 truncate text-nx-ink">{p.name}</span>
                {p.is_controlled && (
                  <span className="rounded border border-nx-amber/50 px-1 text-[10px] uppercase text-nx-amber">
                    {t.controlled}
                  </span>
                )}
                <span className="tabular-nums text-nx-ink">{fmt(p.revenue)}</span>
              </div>
              <div className="ml-6 mt-1 flex items-center gap-2">
                <div className="h-1 flex-1 rounded-full bg-nx-line">
                  <div className="h-1 rounded-full bg-nx-cyan" style={{ width: `${(p.revenue / max) * 100}%` }} />
                </div>
                <span className="w-24 whitespace-nowrap text-right text-xs text-nx-mute tabular-nums">
                  {num(p.quantity)} {t.qty}
                </span>
              </div>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}

export function PaymentMix({
  mix,
  t,
  fmt,
}: {
  mix: Overview["payment_mix"];
  t: Dict;
  fmt: (v: number) => string;
}) {
  const total = mix.reduce((s, m) => s + m.amount, 0) || 1;
  return (
    <Panel title={t.payments}>
      {mix.length === 0 ? (
        <p className="text-sm text-nx-mute">{t.empty}</p>
      ) : (
        <ul className="space-y-3">
          {mix.map((m) => (
            <li key={m.method} className="text-sm">
              <div className="flex justify-between gap-2">
                <span className="text-nx-ink">{t.payment[m.method] ?? m.method}</span>
                <span className="tabular-nums text-nx-mute">
                  {pct((m.amount / total) * 100)} · <span className="text-nx-ink">{fmt(m.amount)}</span>
                </span>
              </div>
              <div className="mt-1 h-1.5 rounded-full bg-nx-line">
                <div className="h-1.5 rounded-full bg-nx-cyan" style={{ width: `${(m.amount / total) * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function ExpiringList({
  items,
  t,
  fmt,
}: {
  items: Overview["expiring_batches"];
  t: Dict;
  fmt: (v: number) => string;
}) {
  return (
    <Panel title={t.expiring} right={<Link href="/reports/expiring" className="text-xs text-nx-cyan hover:underline">→</Link>}>
      {items.length === 0 ? (
        <p className="text-sm text-nx-mute">{t.empty}</p>
      ) : (
        <ul className="divide-y divide-nx-line">
          {items.map((b) => (
            <li key={b.batch_id} className="flex items-center gap-3 py-2 text-sm">
              <span
                className={`w-12 shrink-0 rounded px-1.5 py-0.5 text-center text-xs font-semibold tabular-nums ${
                  b.days_left <= 30 ? "bg-nx-hot/15 text-nx-hot" : "bg-nx-amber/10 text-nx-amber"
                }`}
              >
                {t.daysLeft(b.days_left)}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-nx-ink">{b.name}</span>
                <span className="text-xs text-nx-mute">
                  {t.lot} {b.lot_number} · {num(b.quantity)} {t.qty}
                </span>
              </span>
              <span className="tabular-nums text-nx-mute">{fmt(b.value)}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function Sites({
  sites,
  t,
  fmt,
  selected,
  onSelect,
}: {
  sites: Overview["warehouses"];
  t: Dict;
  fmt: (v: number) => string;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  return (
    <Panel title={t.sites}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wider text-nx-mute">
            <tr>
              <th className="py-1 font-normal" />
              <th className="py-1 text-right font-normal">{t.stock}</th>
              <th className="py-1 text-right font-normal">{t.revenue}</th>
              <th className="py-1 text-right font-normal">{t.kpi.stockouts}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-nx-line">
            {sites.map((s) => (
              <tr
                key={s.id}
                onClick={() => onSelect(selected === s.id ? null : s.id)}
                className={`cursor-pointer transition hover:bg-nx-cyan/5 ${selected === s.id ? "bg-nx-cyan/10" : ""}`}
              >
                <td className="py-2">
                  <div className="text-nx-ink">{s.name}</div>
                  <div className="text-xs text-nx-mute">{t.siteType[s.type] ?? s.type}</div>
                </td>
                <td className="py-2 text-right tabular-nums text-nx-ink">{fmt(s.stock_value)}</td>
                <td className="py-2 text-right tabular-nums text-nx-ink">{fmt(s.revenue_period)}</td>
                <td className={`py-2 text-right tabular-nums ${s.stockouts ? "text-nx-hot" : "text-nx-mute"}`}>
                  {s.stockouts}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export function Pipeline({ o, t }: { o: Overview; t: Dict }) {
  const rx = o.prescriptions.by_status;
  return (
    <Panel title={t.pipeline} right={<Link href="/prescriptions" className="text-xs text-nx-cyan hover:underline">→</Link>}>
      <div className="grid grid-cols-3 gap-2 text-center">
        {(["received", "validated", "partially_dispensed"] as const).map((k) => (
          <div key={k} className="rounded-lg border border-nx-line bg-nx-bg/60 py-3">
            <div className="text-2xl font-semibold tabular-nums text-nx-ink">{rx[k] ?? 0}</div>
            <div className="text-xs text-nx-mute">{t.rxStatus[k]}</div>
          </div>
        ))}
      </div>
      <div className="mt-3 flex items-center justify-between text-sm">
        <span className="text-nx-mute">{t.poPending}</span>
        <span className="font-semibold tabular-nums text-nx-ink">{o.purchase_orders.total}</span>
      </div>
    </Panel>
  );
}

export function RateControl({
  rate,
  t,
  onSave,
}: {
  rate: Overview["currency"];
  t: Dict;
  onSave: (v: number) => Promise<void>;
}) {
  const [value, setValue] = useState(String(rate.htg_per_usd));
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const status =
    rate.source === "defaut" ? t.rateDefault : rate.is_today ? rate.source : `${rate.source} · ${t.rateNotToday}`;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const v = Number(value.replace(",", "."));
    if (!(v > 0)) return;
    setBusy(true);
    setMsg(null);
    try {
      await onSave(v);
      setMsg(t.rateSaved);
    } catch (err: any) {
      setMsg(err?.message ?? tx("Erreur"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-wrap items-center gap-2 text-xs text-nx-mute">
      <label htmlFor="nx-rate">{t.rate} : 1 $ =</label>
      <input
        id="nx-rate"
        inputMode="decimal"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        className="w-20 rounded border border-nx-line bg-nx-bg px-2 py-1 text-right text-nx-ink tabular-nums focus:border-nx-cyan focus:outline-none"
      />
      <span>HTG</span>
      <button
        disabled={busy}
        className="rounded border border-nx-cyan/40 px-2 py-1 text-nx-cyan transition hover:bg-nx-cyan/10 disabled:opacity-50"
      >
        {t.rateSave}
      </button>
      <span className={rate.is_today ? "" : "text-nx-amber"}>({status})</span>
      {msg && <span className="text-nx-ink">{msg}</span>}
    </form>
  );
}

export function Seg<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg border border-nx-line bg-nx-bg p-0.5">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          className={`rounded-md px-2.5 py-1 text-xs transition ${
            o.value === value ? "bg-nx-cyan/15 text-nx-cyan shadow-glow" : "text-nx-mute hover:text-nx-ink"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
