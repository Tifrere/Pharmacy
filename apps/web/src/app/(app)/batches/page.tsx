"use client";
import AppShell from "@/components/AppShell";
import DataTable, { Column } from "@/components/DataTable";
import Pagination from "@/components/Pagination";
import { useList } from "@/hooks/useList";

type Batch = {
  id: string; item_type: string; item_id: string; lot_number: string;
  expiry_date: string; status: string; unit_cost: number | null;
};

export default function BatchesPage() {
  const list = useList<Batch>("batches", "expiry_date");

  const columns: Column<Batch>[] = [
    { key: "lot_number", label: "Lot", sortable: true },
    { key: "item_type", label: "Type" },
    { key: "expiry_date", label: "Péremption", sortable: true },
    { key: "status", label: "Statut" },
    { key: "unit_cost", label: "Coût unitaire" },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header>
          <h1 className="text-2xl font-bold">Lots & Péremptions</h1>
          <p className="text-sm text-slate-500">{list.total} lots</p>
        </header>
        <DataTable columns={columns} rows={list.items} loading={list.loading}
                    sort={list.sort} dir={list.dir} onSort={list.toggleSort} />
        <Pagination page={list.page} pages={list.pages} total={list.total}
                    size={list.size} onPage={list.setPage} onSize={list.setSize} />
      </div>
    </AppShell>
  );
}
