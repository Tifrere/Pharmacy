"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import DataTable, { Column } from "@/components/DataTable";
import CrudModal from "@/components/CrudModal";
import { apiFetch } from "@/lib/api";

type Supplier = {
  id: string;
  name: string;
  contact_name: string | null;
  phone: string | null;
  email: string | null;
  payment_terms_days: number;
  lead_time_days: number;
  is_active: boolean;
};

type Page<T> = { items: T[]; total: number; page: number; size: number };

export default function SuppliersPage() {
  const [rows, setRows] = useState<Supplier[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Partial<Supplier> | null>(null);

  async function load() {
    const res = await apiFetch<Page<Supplier>>(`/api/v1/suppliers?q=${encodeURIComponent(q)}&size=50`);
    setRows(res.items);
    setTotal(res.total);
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [q]);

  async function save() {
    if (!editing) return;
    const body = { ...editing };
    delete (body as any).id;
    if ((editing as any).id) {
      await apiFetch(`/api/v1/suppliers/${(editing as any).id}`, { method: "PATCH", body: JSON.stringify(body) });
    } else {
      await apiFetch("/api/v1/suppliers", { method: "POST", body: JSON.stringify(body) });
    }
    setModalOpen(false);
    await load();
  }

  async function remove(row: Supplier) {
    if (!confirm(tx("Supprimer {0} ?", row.name))) return;
    await apiFetch(`/api/v1/suppliers/${row.id}`, { method: "DELETE" });
    await load();
  }

  const columns: Column<Supplier>[] = [
    { key: "name", label: tx("Nom") },
    { key: "contact_name", label: tx("Contact") },
    { key: "phone", label: tx("Téléphone") },
    { key: "email", label: tx("Email") },
    { key: "payment_terms_days", label: tx("Délai paiement (j)") },
    { key: "lead_time_days", label: tx("Délai livraison (j)") },
    { key: "is_active", label: tx("Actif"), render: (r) => (r.is_active ? "✅" : "—") },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{tx("Fournisseurs")}</h1>
            <p className="text-sm text-slate-500">{total} fournisseurs</p>
          </div>
          <button
            className="bg-black text-white px-4 py-2 rounded"
            onClick={() => { setEditing({ name: "", payment_terms_days: 30, lead_time_days: 7, is_active: true }); setModalOpen(true); }}
          >
            {tx("+ Nouveau")}
          </button>
        </header>
        <input
          className="border p-2 rounded w-full max-w-sm"
          placeholder={tx("Rechercher…")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <DataTable
          columns={columns}
          rows={rows}
          onEdit={(r) => { setEditing(r); setModalOpen(true); }}
          onDelete={remove}
        />
        <CrudModal open={modalOpen} title={(editing as any)?.id ? tx("Éditer fournisseur") : tx("Nouveau fournisseur")} onClose={() => setModalOpen(false)}>
          {editing && (
            <div className="space-y-2">
              <input className="border p-2 rounded w-full" placeholder={tx("Nom")} value={editing.name ?? ""} onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Contact")} value={editing.contact_name ?? ""} onChange={(e) => setEditing({ ...editing, contact_name: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Téléphone")} value={editing.phone ?? ""} onChange={(e) => setEditing({ ...editing, phone: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder={tx("Email")} value={editing.email ?? ""} onChange={(e) => setEditing({ ...editing, email: e.target.value })} />
              <label className="block text-sm">
                <span>{tx("Délai paiement (jours)")}</span>
                <input className="border p-2 rounded w-full mt-1" type="number" value={editing.payment_terms_days ?? 30} onChange={(e) => setEditing({ ...editing, payment_terms_days: parseInt(e.target.value || "0", 10) })} />
              </label>
              <label className="block text-sm">
                <span>{tx("Délai livraison (jours)")}</span>
                <input className="border p-2 rounded w-full mt-1" type="number" value={editing.lead_time_days ?? 7} onChange={(e) => setEditing({ ...editing, lead_time_days: parseInt(e.target.value || "0", 10) })} />
              </label>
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
