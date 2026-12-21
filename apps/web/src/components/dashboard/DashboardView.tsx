"use client";
import { tx, locale } from "@/lib/i18n";
import { useMemo, useState } from "react";
import { DICT } from "@/lib/dashboard/i18n";
import { display, money, num, pct, shortDate } from "@/lib/dashboard/format";
import type { Currency, Lang, Metric, Overview } from "@/lib/dashboard/types";
import { AreaChart, BarChart } from "./charts";
import {
  AlertsPanel,
  ExpiringList,
  KpiCard,
  Panel,
  PaymentMix,
  Pipeline,
  RateControl,
  Seg,
  Sites,
  TopProducts,
} from "./widgets";

export type DashboardControls = {
  lang: Lang;
  setLang: (l: Lang) => void;
  currency: Currency;
  setCurrency: (c: Currency) => void;
  days: number;
  setDays: (d: number) => void;
  warehouseId: string | null;
  setWarehouseId: (id: string | null) => void;
  onRefresh: () => void;
  onSaveRate: (v: number) => Promise<void>;
  refreshing: boolean;
};

export default function DashboardView({ o, c }: { o: Overview; c: DashboardControls }) {
  const t = DICT[c.lang];
  const rate = o.currency.htg_per_usd;
  const fmt = (v: number) => money(v, c.currency, rate);
  const fmtC = (v: number) => money(v, c.currency, rate, true);
  const [metric, setMetric] = useState<Metric>("revenue");
  const [table, setTable] = useState(false);

  const series = o.sales_series;
  const points = useMemo(
    () =>
      series.map((d) => ({
        label: shortDate(d.date, c.lang),
        // Montants convertis avant le tracé pour que les graduations tombent sur des valeurs rondes
        value:
          metric === "margin_pct" ? d.margin_pct : metric === "revenue" ? (c.currency === "HTG" ? d.revenue : d.revenue / rate) : d.tickets,
        detail:
          metric === "revenue"
            ? `${num(d.tickets)} ${t.kpi.tickets}`
            : metric === "tickets"
              ? fmt(d.revenue)
              : `${fmt(d.net_revenue - d.cost)}`,
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [series, metric, c.lang, c.currency, rate],
  );
  const metricFmt = (v: number) =>
    metric === "revenue" ? display(v, c.currency, true) : metric === "tickets" ? num(v) : `${num(v)} %`;

  const nowHour = new Date(o.generated_at).getHours();
  const hourly = o.hourly_today
    .filter((h) => h.hour >= 6 && h.hour <= 22)
    .map((h) => ({
      label: `${h.hour}h`,
      value: c.currency === "HTG" ? h.revenue : h.revenue / rate,
      detail: `${h.tickets} ${t.kpi.tickets}`,
      muted: h.hour > nowHour,
    }));

  const k = o.kpis;
  const site = o.warehouses.find((w) => w.id === c.warehouseId);
  const updated = new Date(o.generated_at).toLocaleTimeString(locale(), {
    hour: "2-digit",
    minute: "2-digit",
  });
  const last14 = series.slice(-14);

  return (
    <div className="relative min-h-screen bg-nx-bg text-nx-ink">
      {/* trame de fond */}
      <div
        className="pointer-events-none absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage:
            "linear-gradient(#1b2a3d55 1px, transparent 1px), linear-gradient(90deg, #1b2a3d55 1px, transparent 1px)",
          backgroundSize: "48px 48px",
          maskImage: "radial-gradient(ellipse at top, black 20%, transparent 75%)",
        }}
      />
      <div className="relative mx-auto max-w-[1500px] space-y-5 p-5 lg:p-8">
        {/* En-tête */}
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-nx-cyan">
              <span className="h-1.5 w-1.5 animate-pulseDot rounded-full bg-nx-ok" />
              {t.live} · {t.updated(updated)}
            </div>
            <h1 className="mt-1 text-3xl font-semibold tracking-tight">
              {t.title}
              <span className="ml-3 text-base font-normal text-nx-mute">{site ? site.name : t.network}</span>
            </h1>
            <p className="text-sm text-nx-mute">{t.subtitle}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label={t.sites}
              value={c.warehouseId ?? ""}
              onChange={(e) => c.setWarehouseId(e.target.value || null)}
              className="rounded-lg border border-nx-line bg-nx-bg px-2.5 py-1.5 text-xs text-nx-ink focus:border-nx-cyan focus:outline-none"
            >
              <option value="">{t.network}</option>
              {o.warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <Seg
              label={t.period}
              value={c.days}
              onChange={c.setDays}
              options={[7, 30, 90].map((d) => ({ value: d, label: t.days(d) }))}
            />
            <Seg
              label={tx("Devise")}
              value={c.currency}
              onChange={c.setCurrency}
              options={[
                { value: "HTG", label: "HTG" },
                { value: "USD", label: "USD" },
              ]}
            />
            <Seg
              label={tx("Langue / Language")}
              value={c.lang}
              onChange={c.setLang}
              options={[
                { value: "fr", label: "FR" },
                { value: "en", label: "EN" },
              ]}
            />
            <button
              type="button"
              onClick={c.onRefresh}
              className="rounded-lg border border-nx-line px-2.5 py-1.5 text-xs text-nx-mute transition hover:border-nx-cyan/60 hover:text-nx-cyan"
            >
              <span className={c.refreshing ? "inline-block animate-spin" : ""}>↻</span> {t.refresh}
            </button>
          </div>
        </header>

        <RateControl key={`${o.currency.htg_per_usd}-${o.currency.rate_date}`} rate={o.currency} t={t} onSave={c.onSaveRate} />

        {/* KPI */}
        <section className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <KpiCard
            label={t.kpi.sales_today}
            value={fmt(k.sales_today)}
            delta={k.sales_today_delta_pct}
            deltaLabel={t.kpi.vsYesterday}
            sub={`${k.tickets_today} ${t.kpi.tickets} · ${t.kpi.avg_basket} ${fmtC(k.avg_basket_today)}`}
            spark={last14.map((d) => d.revenue)}
          />
          <KpiCard
            label={`${t.chart.revenue} · ${t.days(o.period.days)}`}
            value={fmtC(k.sales_period)}
            delta={k.sales_period_delta_pct}
            deltaLabel={t.kpi.vsPrevious}
            spark={series.map((d) => d.revenue)}
          />
          <KpiCard
            label={t.kpi.gross_margin}
            value={pct(k.gross_margin_pct)}
            spark={last14.map((d) => d.margin_pct ?? 0)}
          />
          <KpiCard label={t.kpi.stock_value} value={fmtC(k.stock_value)} sub={`${num(k.active_products)} ${t.kpi.active_products.toLowerCase()}`} />
          <KpiCard
            label={t.kpi.prescriptions_today}
            value={num(k.prescriptions_today)}
            sub={`${k.controlled_out_today} ${t.kpi.controlled_today}`}
            href="/prescriptions"
          />
          <KpiCard
            label={t.kpi.stockouts}
            value={num(k.stockouts)}
            tone={k.stockouts > 0 ? "hot" : "cyan"}
            href="/reports/stockouts"
          />
        </section>

        {/* Ventes + alertes */}
        <section className="grid gap-4 xl:grid-cols-3">
          <Panel
            className="xl:col-span-2"
            title={t.chart.title}
            right={
              <div className="flex items-center gap-2">
                <Seg
                  label={t.chart.title}
                  value={metric}
                  onChange={setMetric}
                  options={[
                    { value: "revenue", label: t.chart.revenue },
                    { value: "tickets", label: t.chart.tickets },
                    { value: "margin_pct", label: t.chart.margin_pct },
                  ]}
                />
                <button
                  type="button"
                  onClick={() => setTable(!table)}
                  className="text-xs text-nx-mute underline-offset-2 hover:text-nx-cyan hover:underline"
                >
                  {table ? t.chart.hideTable : t.chart.showTable}
                </button>
              </div>
            }
          >
            {table ? (
              <div className="max-h-64 overflow-auto">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-nx-panel text-left text-xs uppercase text-nx-mute">
                    <tr>
                      <th className="py-1 font-normal">{t.chart.date}</th>
                      <th className="py-1 text-right font-normal">{t.chart.revenue}</th>
                      <th className="py-1 text-right font-normal">{t.chart.tickets}</th>
                      <th className="py-1 text-right font-normal">{t.chart.margin_pct}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-nx-line tabular-nums">
                    {[...series].reverse().map((d) => (
                      <tr key={d.date}>
                        <td className="py-1 text-nx-mute">{shortDate(d.date, c.lang)}</td>
                        <td className="py-1 text-right">{fmt(d.revenue)}</td>
                        <td className="py-1 text-right">{d.tickets}</td>
                        <td className="py-1 text-right">{pct(d.margin_pct)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <AreaChart points={points} format={metricFmt} ariaLabel={t.chart.title} />
            )}
          </Panel>
          <AlertsPanel alerts={o.alerts} t={t} />
        </section>

        {/* Activité horaire + pipeline */}
        <section className="grid gap-4 xl:grid-cols-3">
          <Panel title={t.hourly} className="xl:col-span-2">
            <BarChart bars={hourly} format={(v) => display(v, c.currency)} ariaLabel={t.hourly} />
          </Panel>
          <Pipeline o={o} t={t} />
        </section>

        {/* Produits, paiements, péremptions */}
        <section className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
          <TopProducts items={o.top_products} t={t} fmt={fmtC} />
          <PaymentMix mix={o.payment_mix} t={t} fmt={fmtC} />
          <ExpiringList items={o.expiring_batches} t={t} fmt={fmtC} />
        </section>

        {o.warehouses.length > 0 && (
          <Sites sites={o.warehouses} t={t} fmt={fmtC} selected={c.warehouseId} onSelect={c.setWarehouseId} />
        )}

        <footer className="flex flex-wrap justify-between gap-2 border-t border-nx-line pt-4 text-xs text-nx-mute">
          <span>{t.aiNote}</span>
          <span>{tx("NEURYNEX Pharmacy · Developed by CARIBEXA")}</span>
        </footer>
      </div>
    </div>
  );
}
