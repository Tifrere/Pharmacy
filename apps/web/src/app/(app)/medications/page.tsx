"use client";
import { tx } from "@/lib/i18n";
import { useState } from "react";
import AppShell from "@/components/AppShell";
import PriceCell from "@/components/PriceCell";
import DataTable, { Column } from "@/components/DataTable";
import CrudModal from "@/components/CrudModal";
import ImportButton from "@/components/ImportButton";
import ExportButton from "@/components/ExportButton";
import Pagination from "@/components/Pagination";
import { useList } from "@/hooks/useList";
import { SupplierChips, SupplierDrawer, SupplierFilter, SupplierRef, SupplierSelect, useSuppliers } from "@/components/SupplierTrace";
import { apiFetch } from "@/lib/api";

type Medication = {
  id: string; code: string; name: string; dci: string | null;
  form: string | null; strength: string | null; atc_code: string | null;
  barcode: string | null; is_controlled: boolean;
  requires_prescription: boolean; default_tax_rate: number; is_active: boolean;
  suppliers?: SupplierRef[];
  default_supplier_id?: string | null;
  default_supplier?: SupplierRef | null;
  price?: number | null; promo_price?: number | null;
};

const empty: Partial<Medication> = {
  code: "", name: "", dci: "", form: "", strength: "", atc_code: "", barcode: "",
  is_controlled: false, requires_prescription: false, default_tax_rate: 0, is_active: true,
  default_supplier_id: null,
};

export default function MedicationsPage() {
  const [supplierId, setSupplierId] = useState("");
  const list = useList<Medication>("medications", "name", { supplier_id: supplierId });
  const suppliers = useSuppliers();
  const [traced, setTraced] = useState<Medication | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Partial<Medication> | null>(null);
  const [saveErr, setSaveErr] = useState<string | null>(null);

  async function save() {
    if (!editing) return;
    setSaveErr(null);
    const body = { ...editing };
    delete (body as any).id;
    delete (body as any).suppliers;
    delete (body as any).default_supplier;
    try {
      if ((editing as any).id) {
        await apiFetch(`/api/v1/medications/${(editing as any).id}`, { method: "PATCH", body: JSON.stringify(body) });
      } else {
        await apiFetch("/api/v1/medications", { method: "POST", body: JSON.stringify(body) });
      }
      setModalOpen(false);
      await list.reload();
    } catch (e: any) {
      setSaveErr(e.message);
    }
  }

  async function remove(row: Medication) {
    if (!confirm(tx("Supprimer {0} ?", row.name))) return;
    await apiFetch(`/api/v1/medications/${row.id}`, { method: "DELETE" });
    await list.reload();
  }

  const columns: Column<Medication>[] = [
    { key: "code", label: tx("Code"), sortable: true },
    { key: "name", label: tx("Nom"), sortable: true },
    { key: "dci", label: "DCI", sortable: true },
    { key: "form", label: tx("Forme") },
    { key: "strength", label: tx("Dosage") },
    { key: "atc_code", label: "ATC", sortable: true },
    { key: "price", label: tx("Prix public"), render: (r) => <PriceCell price={r.price} promo={r.promo_price} /> },
    { key: "suppliers", label: tx("Fournisseurs"), render: (r) => <SupplierChips suppliers={r.suppliers ?? []} defaultSupplier={r.default_supplier} onOpen={() => setTraced(r)} /> },
    { key: "is_controlled", label: tx("Réglementé"), render: (r) => (r.is_controlled ? "✅" : "—") },
    { key: "is_active", label: tx("Actif"), render: (r) => (r.is_active ? "✅" : "—") },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-2xl font-bold">{tx("Médicaments")}</h1>
            <p className="text-sm text-slate-500">{list.total} {tx("références")}{supplierId && tx(" pour ce fournisseur")}</p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <ImportButton entity="medications" onDone={list.reload} />
            <ExportButton entity="medications" />
            <button
              className="bg-black text-white px-4 py-2 rounded"
              onClick={() => { setEditing({ ...empty }); setModalOpen(true); }}
            >
              {tx("+ Nouveau")}
            </button>
          </div>
        </header>

        <div className="flex flex-wrap items-center gap-3">
          <input
            className="border p-2 rounded w-full max-w-sm"
            placeholder={tx("Rechercher nom, DCI, code, ATC…")}
            value={list.q}
            onChange={(e) => list.setQ(e.target.value)}
          />
          <SupplierFilter suppliers={suppliers} value={supplierId} onChange={setSupplierId} />
        </div>

        {list.error && <p className="text-red-600 text-sm">{list.error}</p>}

        <DataTable
          columns={columns}
          rows={list.items}
          loading={list.loading}
          sort={list.sort}
          dir={list.dir}
          onSort={list.toggleSort}
          onEdit={(r) => { setEditing(r); setModalOpen(true); }}
          onDelete={remove}
        />

        <Pagination
          page={list.page}
          pages={list.pages}
          total={list.total}
          size={list.size}
          onPage={list.setPage}
          onSize={list.setSize}
        />

        <SupplierDrawer resource="medications" item={traced} onClose={() => setTraced(null)} />

        <CrudModal
          open={modalOpen}
          title={(editing as any)?.id ? tx("Éditer médicament") : tx("Nouveau médicament")}
          onClose={() => setModalOpen(false)}
        >
          {editing && (
            <div className="space-y-2">
              <Field label={tx("Code")} value={editing.code ?? ""} onChange={(v) => setEditing({ ...editing, code: v })} />
              <Field label={tx("Nom")} value={editing.name ?? ""} onChange={(v) => setEditing({ ...editing, name: v })} />
              <Field label="DCI" value={editing.dci ?? ""} onChange={(v) => setEditing({ ...editing, dci: v })} />
              <Field label={tx("Forme")} value={editing.form ?? ""} onChange={(v) => setEditing({ ...editing, form: v })} />
              <Field label={tx("Dosage")} value={editing.strength ?? ""} onChange={(v) => setEditing({ ...editing, strength: v })} />
              <Field label="ATC" value={editing.atc_code ?? ""} onChange={(v) => setEditing({ ...editing, atc_code: v })} />
              <Field label={tx("Code-barres")} value={editing.barcode ?? ""} onChange={(v) => setEditing({ ...editing, barcode: v })} />
              <SupplierSelect suppliers={suppliers} value={editing.default_supplier_id} onChange={(v) => setEditing({ ...editing, default_supplier_id: v })} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!editing.is_controlled} onChange={(e) => setEditing({ ...editing, is_controlled: e.target.checked })} />
                {tx("Médicament réglementé")}
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!editing.requires_prescription} onChange={(e) => setEditing({ ...editing, requires_prescription: e.target.checked })} />
                {tx("Ordonnance requise")}
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!editing.is_active} onChange={(e) => setEditing({ ...editing, is_active: e.target.checked })} />
                {tx("Actif")}
              </label>
              {saveErr && <p className="text-red-600 text-sm">{saveErr}</p>}
              <div className="flex justify-end gap-2 pt-2">
                <button className="px-4 py-2" onClick={() => setModalOpen(false)}>{tx("Annuler")}</button>
                <button className="bg-black text-white px-4 py-2 rounded" onClick={save}>{tx("Enregistrer")}</button>
              </div>
            </div>
          )}
        </CrudModal>
      </div>
    </AppShell>
  );
}

function Field({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block text-sm">
      <span className="text-slate-600">{label}</span>
      <input className="border p-2 rounded w-full mt-1" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}
