"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

type Reservation = {
  id: string; stock_item_id: string; warehouse_id: string; location_id: string;
  item_type: string; item_id: string; batch_id: string; quantity: number;
  status: string; reference_type: string | null; reference_id: string | null;
  reason: string | null; reserved_at: string; expires_at: string | null;
  resolved_at: string | null;
};

type Page<T> = { items: T[]; total: number; page: number; size: number; pages: number };

const STATUS_STYLE: Record<string, string> = {
  active: "bg-blue-100 text-blue-700",
  consumed: "bg-green-100 text-green-700",
  released: "bg-slate-100 text-slate-700",
  expired: "bg-red-100 text-red-700",
};

export default function ReservationsPage() {
  const [rows, setRows] = useState<Reservation[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState<string>("active");
  const [err, setErr] = useState<string | null>(null);

  async function load() {
    setErr(null);
    try {
      const params = new URLSearchParams({ size: "100" });
      if (statusFilter) params.set("status", statusFilter);
      const res = await apiFetch<Page<Reservation>>(`/api/v1/stock/reservations?${params}`);
      setRows(res.items); setTotal(res.total);
    } catch (e: any) { setErr(e.message); }
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [statusFilter]);

  async function release(r: Reservation) {
    if (!confirm(tx("Libérer la réservation de {0} ?", r.quantity))) return;
    try {
      await apiFetch("/api/v1/stock/release", {
        method: "POST",
        body: JSON.stringify({ reservation_id: r.id, reason: "Libération manuelle" }),
      });
      await load();
    } catch (e: any) { setErr(e.message); }
  }

  async function consume(r: Reservation) {
    if (!confirm(tx("Consommer (sortir du stock) {0} ?", r.quantity))) return;
    try {
      await apiFetch("/api/v1/stock/consume", {
        method: "POST",
        body: JSON.stringify({ reservation_id: r.id }),
      });
      await load();
    } catch (e: any) { setErr(e.message); }
  }

  async function expire() {
    if (!confirm(tx("Expirer toutes les réservations dues ?"))) return;
    try {
      const res = await apiFetch<{ expired: number }>("/api/v1/stock/reservations/expire", {
        method: "POST",
      });
      alert(tx("{0} réservation(s) expirée(s)", res.expired));
      await load();
    } catch (e: any) { setErr(e.message); }
  }

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{tx("Réservations de stock")}</h1>
            <p className="text-sm text-slate-500">{total} {tx("réservation(s)")}</p>
          </div>
          <div className="flex items-center gap-2">
            <select
              className="border p-2 rounded"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="active">{tx("Actives")}</option>
              <option value="consumed">{tx("Consommées")}</option>
              <option value="released">{tx("Libérées")}</option>
              <option value="expired">{tx("Expirées")}</option>
              <option value="">{tx("Toutes")}</option>
            </select>
            <button className="border px-4 py-2 rounded text-sm" onClick={expire}>
              {tx("Expirer les dues")}
            </button>
          </div>
        </header>

        {err && <p className="text-red-600 text-sm">{err}</p>}

        <div className="bg-white border rounded overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600">
              <tr>
                <th className="text-left px-3 py-2">{tx("Item")}</th>
                <th className="text-left px-3 py-2">{tx("Type")}</th>
                <th className="text-right px-3 py-2">{tx("Quantité")}</th>
                <th className="text-left px-3 py-2">{tx("Référence")}</th>
                <th className="text-left px-3 py-2">{tx("Statut")}</th>
                <th className="text-left px-3 py-2">{tx("Expire")}</th>
                <th className="px-3 py-2 w-40" />
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                  {tx("Aucune réservation")}
                </td></tr>
              )}
              {rows.map((r) => (
                <tr key={r.id} className="border-t">
                  <td className="px-3 py-2 font-mono text-xs">{r.item_id.slice(0, 8)}…</td>
                  <td className="px-3 py-2">{r.item_type}</td>
                  <td className="px-3 py-2 text-right">{r.quantity}</td>
                  <td className="px-3 py-2 text-xs">
                    {r.reference_type ?? "—"}
                    {r.reference_id && <> · {r.reference_id.slice(0, 8)}…</>}
                  </td>
                  <td className="px-3 py-2">
                    <span className={`text-xs rounded px-2 py-0.5 ${STATUS_STYLE[r.status] ?? ""}`}>
                      {r.status}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-xs">
                    {r.expires_at ? new Date(r.expires_at).toLocaleString() : "—"}
                  </td>
                  <td className="px-3 py-2 text-right space-x-2">
                    {r.status === "active" && (
                      <>
                        <button className="text-green-600 hover:underline text-xs" onClick={() => consume(r)}>
                          {tx("Consommer")}
                        </button>
                        <button className="text-red-600 hover:underline text-xs" onClick={() => release(r)}>
                          {tx("Libérer")}
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
