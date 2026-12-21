"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

type Line = {
  batch_id: string; lot_number: string; item_type: string; item_id: string;
  code: string | null; name: string | null; expiry_date: string;
  days_to_expiry: number; quantity_remaining: number; bucket: string;
  value_at_cost: number | null;
};
type Report = {
  generated_at: string; horizon_days: number; total_lines: number;
  total_quantity: number; total_value: number; lines: Line[];
};

const BUCKET_LABEL: Record<string, string> = {
  expired: tx("Expiré"), j0_j7: tx("≤ 7 jours"), j8_j30: tx("8–30 jours"), j31_j90: tx("31–90 jours"),
};
const BUCKET_STYLE: Record<string, string> = {
  expired: "bg-red-100 text-red-700",
  j0_j7: "bg-orange-100 text-orange-700",
  j8_j30: "bg-yellow-100 text-yellow-700",
  j31_j90: "bg-slate-100 text-slate-700",
};

export default function ExpiringReportPage() {
  const [horizon, setHorizon] = useState(90);
  const [data, setData] = useState<Report | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<Report>(`/api/v1/reports/expiring?horizon_days=${horizon}`)
      .then(setData).catch((e) => setErr(e.message));
  }, [horizon]);

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <h1 className="text-2xl font-bold">{tx("Rapport péremptions")}</h1>
          <select
            className="border p-2 rounded"
            value={horizon}
            onChange={(e) => setHorizon(parseInt(e.target.value, 10))}
          >
            <option value={30}>{tx("30 jours")}</option>
            <option value={60}>{tx("60 jours")}</option>
            <option value={90}>{tx("90 jours")}</option>
            <option value={180}>{tx("180 jours")}</option>
          </select>
        </header>
        {err && <p className="text-red-600">{err}</p>}
        {!data && !err && <p>{tx("Chargement…")}</p>}
        {data && (
          <>
            <div className="grid grid-cols-3 gap-4">
              <Card label={tx("Lignes")} value={data.total_lines.toString()} />
              <Card label={tx("Quantité totale")} value={data.total_quantity.toFixed(0)} />
              <Card label={tx("Valeur (coût)")} value={`$${data.total_value.toLocaleString()}`} />
            </div>
            <div className="bg-white border rounded overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="text-left px-3 py-2">{tx("Lot")}</th>
                    <th className="text-left px-3 py-2">{tx("Code")}</th>
                    <th className="text-left px-3 py-2">{tx("Nom")}</th>
                    <th className="text-left px-3 py-2">{tx("Expiration")}</th>
                    <th className="text-right px-3 py-2">{tx("Jours")}</th>
                    <th className="text-right px-3 py-2">{tx("Qté")}</th>
                    <th className="text-left px-3 py-2">{tx("Statut")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.length === 0 && (
                    <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-400">{tx("Aucun lot concerné")}</td></tr>
                  )}
                  {data.lines.map((l) => (
                    <tr key={l.batch_id} className="border-t">
                      <td className="px-3 py-2 font-mono">{l.lot_number}</td>
                      <td className="px-3 py-2 font-mono">{l.code ?? "—"}</td>
                      <td className="px-3 py-2">{l.name ?? "—"}</td>
                      <td className="px-3 py-2">{l.expiry_date}</td>
                      <td className="px-3 py-2 text-right">{l.days_to_expiry}</td>
                      <td className="px-3 py-2 text-right">{l.quantity_remaining}</td>
                      <td className="px-3 py-2">
                        <span className={`text-xs rounded px-2 py-0.5 ${BUCKET_STYLE[l.bucket]}`}>
                          {BUCKET_LABEL[l.bucket]}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </AppShell>
  );
}

function Card({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-white border rounded p-4">
      <div className="text-sm text-slate-500">{label}</div>
      <div className="text-2xl font-semibold">{value}</div>
    </div>
  );
}
