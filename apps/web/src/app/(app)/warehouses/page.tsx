"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

type Warehouse = { id: string; code: string; name: string; type: string; is_active: boolean };

export default function WarehousesPage() {
  const [rows, setRows] = useState<Warehouse[]>([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");

  async function load() {
    const res = await apiFetch<{ items: Warehouse[] }>("/api/v1/warehouses?size=50");
    setRows(res.items);
  }
  useEffect(() => { load(); }, []);

  async function create() {
    await apiFetch("/api/v1/warehouses", { method: "POST", body: JSON.stringify({ code, name }) });
    setCode(""); setName("");
    await load();
  }

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <h1 className="text-2xl font-bold">{tx("Entrepôts")}</h1>
        <div className="flex gap-2">
          <input className="border p-2 rounded" placeholder={tx("Code")} value={code} onChange={e => setCode(e.target.value)} />
          <input className="border p-2 rounded" placeholder={tx("Nom")} value={name} onChange={e => setName(e.target.value)} />
          <button className="bg-black text-white px-4 py-2 rounded" onClick={create}>{tx("+ Créer")}</button>
        </div>
        <ul className="space-y-1">
          {rows.map(w => (
            <li key={w.id} className="border rounded p-3">
              <span className="font-mono text-xs">{w.code}</span> — {w.name}
            </li>
          ))}
        </ul>
      </div>
    </AppShell>
  );
}
