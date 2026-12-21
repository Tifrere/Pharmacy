"use client";
import { tx } from "@/lib/i18n";
import { useState } from "react";
import AppShell from "@/components/AppShell";
import DataTable, { Column } from "@/components/DataTable";
import Pagination from "@/components/Pagination";
import { useList } from "@/hooks/useList";
import { apiFetch } from "@/lib/api";

type StockItem = {
  id: string; warehouse_id: string; location_id: string;
  item_type: string; item_id: string; batch_id: string;
  quantity: number; reserved_quantity: number; reorder_level: number | null;
};

export default function StockPage() {
  const list = useList<StockItem>("stock", "quantity");
  const [err, setErr] = useState<string | null>(null);
  const [showMovement, setShowMovement] = useState(false);
  const [mv, setMv] = useState({
    warehouse_id: "", location_id: "", item_type: "medication",
    item_id: "", batch_id: "", movement_type: "in", quantity: 1, reason: "",
  });

  async function submitMovement() {
    setErr(null);
    try {
      await apiFetch("/api/v1/stock/movements", { method: "POST", body: JSON.stringify(mv) });
      setShowMovement(false);
      await list.reload();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  const columns: Column<StockItem>[] = [
    { key: "warehouse_id", label: tx("Entrepôt") },
    { key: "location_id", label: tx("Emplacement") },
    { key: "item_type", label: tx("Type") },
    { key: "item_id", label: tx("Item") },
    { key: "batch_id", label: tx("Lot") },
    { key: "quantity", label: tx("Qté"), sortable: true },
    { key: "reserved_quantity", label: tx("Réservé") },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{tx("Stock")}</h1>
            <p className="text-sm text-slate-500">{list.total} lignes</p>
          </div>
          <button className="bg-black text-white px-4 py-2 rounded" onClick={() => setShowMovement(true)}>
            {tx("+ Mouvement")}
          </button>
        </header>
        {err && <p className="text-red-600 text-sm">{err}</p>}
        <DataTable columns={columns} rows={list.items} loading={list.loading}
                    sort={list.sort} dir={list.dir} onSort={list.toggleSort} />
        <Pagination page={list.page} pages={list.pages} total={list.total}
                    size={list.size} onPage={list.setPage} onSize={list.setSize} />

        {showMovement && (
          <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
            <div className="bg-white rounded shadow-lg w-full max-w-md p-6 space-y-2">
              <h2 className="text-lg font-semibold">{tx("Nouveau mouvement")}</h2>
              <input className="border p-2 w-full" placeholder={tx("Warehouse ID")} value={mv.warehouse_id}
                     onChange={e => setMv({ ...mv, warehouse_id: e.target.value })} />
              <input className="border p-2 w-full" placeholder={tx("Location ID")} value={mv.location_id}
                     onChange={e => setMv({ ...mv, location_id: e.target.value })} />
              <input className="border p-2 w-full" placeholder={tx("Item ID")} value={mv.item_id}
                     onChange={e => setMv({ ...mv, item_id: e.target.value })} />
              <input className="border p-2 w-full" placeholder={tx("Batch ID")} value={mv.batch_id}
                     onChange={e => setMv({ ...mv, batch_id: e.target.value })} />
              <select className="border p-2 w-full" value={mv.movement_type}
                      onChange={e => setMv({ ...mv, movement_type: e.target.value })}>
                <option value="in">in</option>
                <option value="out">out</option>
                <option value="adjust">adjust</option>
                <option value="return">return</option>
                <option value="disposal">disposal</option>
              </select>
              <input className="border p-2 w-full" type="number" step="0.001" value={mv.quantity}
                     onChange={e => setMv({ ...mv, quantity: parseFloat(e.target.value || "0") })} />
              <input className="border p-2 w-full" placeholder={tx("Raison")} value={mv.reason}
                     onChange={e => setMv({ ...mv, reason: e.target.value })} />
              <div className="flex justify-end gap-2 pt-2">
                <button className="px-4 py-2" onClick={() => setShowMovement(false)}>{tx("Annuler")}</button>
                <button className="bg-black text-white px-4 py-2 rounded" onClick={submitMovement}>OK</button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
