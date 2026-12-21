"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import PriceCell from "@/components/PriceCell";
import DataTable, { Column } from "@/components/DataTable";
import CrudModal from "@/components/CrudModal";
import { apiFetch } from "@/lib/api";
import { SupplierChips, SupplierDrawer, SupplierFilter, SupplierRef, SupplierSelect, useSuppliers } from "@/components/SupplierTrace";

type Product = {
  id: string;
  sku: string;
  name: string;
  category: string | null;
  brand: string | null;
  barcode: string | null;
  is_active: boolean;
  suppliers?: SupplierRef[];
  default_supplier_id?: string | null;
  default_supplier?: SupplierRef | null;
  price?: number | null; promo_price?: number | null;
};

type Page<T> = { items: T[]; total: number; page: number; size: number };

export default function ProductsPage() {
  const [rows, setRows] = useState<Product[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Partial<Product> | null>(null);
  const [supplierId, setSupplierId] = useState("");
  const suppliers = useSuppliers();
  const [traced, setTraced] = useState<Product | null>(null);

  async function load() {
    const res = await apiFetch<Page<Product>>(`/api/v1/products?q=${encodeURIComponent(q)}&size=50${supplierId ? `&supplier_id=${supplierId}` : ""}`);
    setRows(res.items);
    setTotal(res.total);
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [q, supplierId]);

  async function save() {
    if (!editing) return;
    const body = { ...editing };
    delete (body as any).id;
    delete (body as any).suppliers;
    delete (body as any).default_supplier;
    if ((editing as any).id) {
      await apiFetch(`/api/v1/products/${(editing as any).id}`, { method: "PATCH", body: JSON.stringify(body) });
    } else {
      await apiFetch("/api/v1/products", { method: "POST", body: JSON.stringify(body) });
    }
    setModalOpen(false);
    await load();
  }

  async function remove(row: Product) {
    if (!confirm(tx("Supprimer {0} ?", row.name))) return;
    await apiFetch(`/api/v1/products/${row.id}`, { method: "DELETE" });
    await load();
  }

  const columns: Column<Product>[] = [
    { key: "sku", label: "SKU" },
    { key: "name", label: tx("Nom") },
    { key: "category", label: tx("Catégorie") },
    { key: "brand", label: tx("Marque") },
    { key: "barcode", label: tx("Code-barres") },
    { key: "price", label: tx("Prix public"), render: (r) => <PriceCell price={r.price} promo={r.promo_price} /> },
    { key: "suppliers", label: tx("Fournisseurs"), render: (r) => <SupplierChips suppliers={r.suppliers ?? []} defaultSupplier={r.default_supplier} onOpen={() => setTraced(r)} /> },
    { key: "is_active", label: tx("Actif"), render: (r) => (r.is_active ? "✅" : "—") },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{tx("Autres produits")}</h1>
            <p className="text-sm text-slate-500">{total} {tx("références")}</p>
          </div>
          <button
            className="bg-black text-white px-4 py-2 rounded"
            onClick={() => { setEditing({ sku: "", name: "", is_active: true }); setModalOpen(true); }}
          >
            {tx("+ Nouveau")}
          </button>
        </header>
        <div className="flex flex-wrap items-center gap-3">
          <input
            className="border p-2 rounded w-full max-w-sm"
            placeholder={tx("Rechercher…")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <SupplierFilter suppliers={suppliers} value={supplierId} onChange={setSupplierId} />
        </div>
        <SupplierDrawer resource="products" item={traced} onClose={() => setTraced(null)} />
        <DataTable
          columns={columns}
          rows={rows}
          onEdit={(r) => { setEditing(r); setModalOpen(true); }}
          onDelete={remove}
        />
        <CrudModal open={modalOpen} title={(editing as any)?.id ? tx("Éditer produit") : tx("Nouveau produit")} onClose={() => setModalOpen(false)}>
          {editing && (
            <div className="space-y-2">
              <input className="border p-2 rounded w-full" placeholder="SKU" value={editing.sku ?? ""} onChange={(e) => setEditing({ ...editing, sku: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Nom")} value={editing.name ?? ""} onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Catégorie")} value={editing.category ?? ""} onChange={(e) => setEditing({ ...editing, category: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Marque")} value={editing.brand ?? ""} onChange={(e) => setEditing({ ...editing, brand: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Code-barres")} value={editing.barcode ?? ""} onChange={(e) => setEditing({ ...editing, barcode: e.target.value })} />
              <SupplierSelect suppliers={suppliers} value={editing.default_supplier_id} onChange={(v) => setEditing({ ...editing, default_supplier_id: v })} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!editing.is_active} onChange={(e) => setEditing({ ...editing, is_active: e.target.checked })} />
                {tx("Actif")}
              </label>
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
