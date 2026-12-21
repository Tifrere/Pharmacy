"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

type Line = {
  item_type: string; item_id: string; code: string | null; name: string | null;
  warehouse_id: string; warehouse_name: string | null;
  quantity: number; reorder_level: number; shortfall: number; suggested_order_qty: number;
};
type Report = { generated_at: string; total_lines: number; lines: Line[] };

export default function StockoutsReportPage() {
  const [data, setData] = useState<Report | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<Report>("/api/v1/reports/stockouts").then(setData).catch((e) => setErr(e.message));
  }, []);

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <h1 className="text-2xl font-bold">{tx("Rapport ruptures de stock")}</h1>
        {err && <p className="text-red-600">{err}</p>}
        {!data && !err && <p>{tx("Chargement…")}</p>}
        {data && (
          <>
            <p className="text-sm text-slate-500">
              {data.total_lines} {tx("ligne(s) sous le seuil · généré le")} {new Date(data.generated_at).toLocaleString()}
            </p>
            <div className="bg-white border rounded overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="text-left px-3 py-2">{tx("Code")}</th>
                    <th className="text-left px-3 py-2">{tx("Nom")}</th>
                    <th className="text-left px-3 py-2">{tx("Entrepôt")}</th>
                    <th className="text-right px-3 py-2">{tx("Stock")}</th>
                    <th className="text-right px-3 py-2">{tx("Seuil")}</th>
                    <th className="text-right px-3 py-2">{tx("Manque")}</th>
                    <th className="text-right px-3 py-2">{tx("Suggestion")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.lines.length === 0 && (
                    <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-400">{tx("Aucune rupture")}</td></tr>
                  )}
                  {data.lines.map((l, i) => (
                    <tr key={i} className="border-t">
                      <td className="px-3 py-2 font-mono">{l.code ?? "—"}</td>
                      <td className="px-3 py-2">{l.name ?? "—"}</td>
                      <td className="px-3 py-2">{l.warehouse_name ?? l.warehouse_id}</td>
                      <td className="px-3 py-2 text-right">{l.quantity}</td>
                      <td className="px-3 py-2 text-right">{l.reorder_level}</td>
                      <td className="px-3 py-2 text-right text-red-600">{l.shortfall}</td>
                      <td className="px-3 py-2 text-right font-medium">{l.suggested_order_qty}</td>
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
