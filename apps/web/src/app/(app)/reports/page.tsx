"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

type StockoutReport = { total_lines: number };
type ExpiringReport = { total_lines: number; total_value: number; total_quantity: number };

export default function ReportsPage() {
  const [stockouts, setStockouts] = useState<StockoutReport | null>(null);
  const [expiring, setExpiring] = useState<ExpiringReport | null>(null);
  const [horizon, setHorizon] = useState(90);

  useEffect(() => {
    apiFetch<StockoutReport>("/api/v1/reports/stockouts").then(setStockouts).catch(() => {});
  }, []);
  useEffect(() => {
    apiFetch<ExpiringReport>(`/api/v1/reports/expiring?horizon_days=${horizon}`)
      .then(setExpiring).catch(() => {});
  }, [horizon]);

  function downloadSummaryPdf() {
    const token = localStorage.getItem("access_token");
    fetch(
      `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/reports/summary.pdf?horizon_days=${horizon}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : undefined }
    )
      .then((r) => r.blob())
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `summary-${horizon}d.pdf`;
        a.click();
        URL.revokeObjectURL(url);
      });
  }

  function downloadCsv(endpoint: string, filename: string) {
    const token = localStorage.getItem("access_token");
    fetch(
      `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}${endpoint}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : undefined }
    )
      .then((r) => r.blob())
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
      });
  }

  return (
    <AppShell>
      <div className="p-8 space-y-6">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">Rapports</h1>
            <p className="text-sm text-slate-500">Synthèse opérationnelle et exports</p>
          </div>
          <div className="flex items-center gap-2">
            <select
              className="border p-2 rounded"
              value={horizon}
              onChange={(e) => setHorizon(parseInt(e.target.value, 10))}
            >
              <option value={30}>30 jours</option>
              <option value={60}>60 jours</option>
              <option value={90}>90 jours</option>
              <option value={180}>180 jours</option>
            </select>
            <button
              className="bg-black text-white px-4 py-2 rounded"
              onClick={downloadSummaryPdf}
            >
              Télécharger synthèse PDF
            </button>
          </div>
        </header>

        <section className="grid grid-cols-2 md:grid-cols-3 gap-4">
          <Card
            title="Ruptures"
            value={stockouts ? `${stockouts.total_lines}` : "…"}
            subtitle="lignes sous le seuil"
            href="/reports/stockouts"
            csvEndpoint="/api/v1/reports/stockouts.csv"
            csvName="stockouts.csv"
          />
          <Card
            title="Péremptions"
            value={expiring ? `${expiring.total_lines}` : "…"}
            subtitle={expiring ? `${expiring.total_quantity} u · $${expiring.total_value.toLocaleString()}` : ""}
            href="/reports/expiring"
            csvEndpoint={`/api/v1/reports/expiring.csv?horizon_days=${horizon}`}
            csvName={`expiring-${horizon}d.csv`}
          />
        </section>

        <section className="text-sm text-slate-600">
          <p>
            Le PDF combiné regroupe la synthèse KPI, le tableau ruptures et le
            tableau péremptions — utile pour un envoi direction ou fournisseur.
          </p>
        </section>
      </div>
    </AppShell>
  );
}

function Card({
  title, value, subtitle, href, csvEndpoint, csvName,
}: {
  title: string;
  value: string;
  subtitle: string;
  href: string;
  csvEndpoint: string;
  csvName: string;
}) {
  function downloadCsv(e: React.MouseEvent) {
    e.preventDefault();
    const token = localStorage.getItem("access_token");
    fetch(
      `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}${csvEndpoint}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : undefined }
    )
      .then((r) => r.blob())
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = csvName;
        a.click();
        URL.revokeObjectURL(url);
      });
  }

  return (
    <div className="bg-white border rounded p-4 space-y-2">
      <div className="text-sm text-slate-500">{title}</div>
      <div className="text-2xl font-semibold">{value}</div>
      <div className="text-xs text-slate-500">{subtitle}</div>
      <div className="flex gap-3 pt-2 text-sm">
        <Link href={href} className="text-blue-600 hover:underline">
          Voir
        </Link>
        <button className="text-slate-600 hover:underline" onClick={downloadCsv}>
          CSV
        </button>
      </div>
    </div>
  );
}
