"use client";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import DataTable, { Column } from "@/components/DataTable";
import CrudModal from "@/components/CrudModal";
import { apiFetch } from "@/lib/api";

type Patient = {
  id: string;
  first_name: string;
  last_name: string;
  dob: string | null;
  gender: string | null;
  phone: string | null;
  email: string | null;
  address: string | null;
  insurance_id: string | null;
};

type Page<T> = { items: T[]; total: number; page: number; size: number };

export default function PatientsPage() {
  const [rows, setRows] = useState<Patient[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Partial<Patient> | null>(null);

  async function load() {
    const res = await apiFetch<Page<Patient>>(`/api/v1/patients?q=${encodeURIComponent(q)}&size=50`);
    setRows(res.items);
    setTotal(res.total);
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [q]);

  async function save() {
    if (!editing) return;
    const body = { ...editing };
    delete (body as any).id;
    if ((editing as any).id) {
      await apiFetch(`/api/v1/patients/${(editing as any).id}`, { method: "PATCH", body: JSON.stringify(body) });
    } else {
      await apiFetch("/api/v1/patients", { method: "POST", body: JSON.stringify(body) });
    }
    setModalOpen(false);
    await load();
  }

  async function remove(row: Patient) {
    if (!confirm(`Supprimer ${row.first_name} ${row.last_name} ?`)) return;
    await apiFetch(`/api/v1/patients/${row.id}`, { method: "DELETE" });
    await load();
  }

  const columns: Column<Patient>[] = [
    { key: "last_name", label: "Nom" },
    { key: "first_name", label: "Prénom" },
    { key: "dob", label: "Naissance" },
    { key: "phone", label: "Téléphone" },
    { key: "email", label: "Email" },
    { key: "insurance_id", label: "Assurance" },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">Patients</h1>
            <p className="text-sm text-slate-500">{total} patients</p>
          </div>
          <button
            className="bg-black text-white px-4 py-2 rounded"
            onClick={() => { setEditing({ first_name: "", last_name: "" }); setModalOpen(true); }}
          >
            + Nouveau
          </button>
        </header>
        <input
          className="border p-2 rounded w-full max-w-sm"
          placeholder="Rechercher…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <DataTable
          columns={columns}
          rows={rows}
          onEdit={(r) => { setEditing(r); setModalOpen(true); }}
          onDelete={remove}
        />
        <CrudModal open={modalOpen} title={(editing as any)?.id ? "Éditer patient" : "Nouveau patient"} onClose={() => setModalOpen(false)}>
          {editing && (
            <div className="space-y-2">
              <input className="border p-2 rounded w-full" placeholder="Prénom" value={editing.first_name ?? ""} onChange={(e) => setEditing({ ...editing, first_name: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder="Nom" value={editing.last_name ?? ""} onChange={(e) => setEditing({ ...editing, last_name: e.target.value })} />
              <input className="border p-2 rounded w-full" type="date" value={editing.dob ?? ""} onChange={(e) => setEditing({ ...editing, dob: e.target.value || null })} />
              <input className="border p-2 rounded w-full" placeholder="Téléphone" value={editing.phone ?? ""} onChange={(e) => setEditing({ ...editing, phone: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder="Email" value={editing.email ?? ""} onChange={(e) => setEditing({ ...editing, email: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder="Adresse" value={editing.address ?? ""} onChange={(e) => setEditing({ ...editing, address: e.target.value })} />
              <input className="border p-2 rounded w-full" placeholder="N° assurance" value={editing.insurance_id ?? ""} onChange={(e) => setEditing({ ...editing, insurance_id: e.target.value })} />
              <div className="flex justify-end gap-2 pt-2">
                <button className="px-4 py-2" onClick={() => setModalOpen(false)}>Annuler</button>
                <button className="bg-black text-white px-4 py-2 rounded" onClick={save}>Enregistrer</button>
              </div>
            </div>
          )}
        </CrudModal>
      </div>
    </AppShell>
  );
}
