"use client";
import { tx } from "@/lib/i18n";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import DataTable, { Column } from "@/components/DataTable";
import { apiFetch } from "@/lib/api";

type User = {
  id: string; email: string; full_name: string;
  roles: string[]; is_active: boolean; last_login_at: string | null;
};

type Page<T> = { items: T[]; total: number; page: number; size: number; pages: number };

const ROLES = ["admin", "pharmacist", "stock_manager", "cashier", "auditor"];

export default function UsersPage() {
  const [rows, setRows] = useState<User[]>([]);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [invite, setInvite] = useState({ email: "", full_name: "", roles: ["cashier"] as string[] });
  const [inviteResult, setInviteResult] = useState<{ token: string } | null>(null);

  async function load() {
    try {
      const res = await apiFetch<Page<User>>("/api/v1/users?size=50");
      setRows(res.items);
      setTotal(res.total);
    } catch (e: any) {
      setErr(e.message);
    }
  }
  useEffect(() => { load(); }, []);

  async function submitInvite() {
    setErr(null);
    try {
      const res = await apiFetch<{ token: string; invitation_id: string }>("/api/v1/auth/invite", {
        method: "POST",
        body: JSON.stringify(invite),
      });
      setInviteResult(res);
      setInviteOpen(false);
      setInvite({ email: "", full_name: "", roles: ["cashier"] });
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function remove(u: User) {
    if (!confirm(tx("Supprimer {0} ?", u.email))) return;
    try {
      await apiFetch(`/api/v1/users/${u.id}`, { method: "DELETE" });
      await load();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  const columns: Column<User>[] = [
    { key: "email", label: tx("Email") },
    { key: "full_name", label: tx("Nom") },
    { key: "roles", label: tx("Rôles"), render: (r) => r.roles.join(", ") },
    { key: "is_active", label: tx("Actif"), render: (r) => (r.is_active ? "✅" : "—") },
    { key: "last_login_at", label: tx("Dernière connexion"), render: (r) => r.last_login_at ?? "—" },
  ];

  return (
    <AppShell>
      <div className="p-8 space-y-4">
        <header className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{tx("Utilisateurs")}</h1>
            <p className="text-sm text-slate-500">{total} utilisateurs</p>
          </div>
          <button className="bg-black text-white px-4 py-2 rounded" onClick={() => setInviteOpen(true)}>
            {tx("+ Inviter")}
          </button>
        </header>

        {err && <p className="text-red-600 text-sm">{err}</p>}

        {inviteResult && (
          <div className="bg-yellow-50 border border-yellow-200 rounded p-4 text-sm space-y-2">
            <p className="font-medium">{tx("Invitation créée — transmettez ce token à l'utilisateur :")}</p>
            <code className="block break-all bg-white border rounded p-2">{inviteResult.token}</code>
            <button
              className="text-xs underline"
              onClick={() => { navigator.clipboard.writeText(inviteResult.token); }}
            >
              {tx("Copier")}
            </button>
            <button
              className="ml-4 text-xs underline"
              onClick={() => setInviteResult(null)}
            >
              {tx("Fermer")}
            </button>
          </div>
        )}

        <DataTable columns={columns} rows={rows} onDelete={remove} />

        {inviteOpen && (
          <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
            <div className="bg-white rounded shadow-lg w-full max-w-md p-6 space-y-3">
              <h2 className="text-lg font-semibold">{tx("Inviter un utilisateur")}</h2>
              <input
                className="border p-2 rounded w-full" placeholder={tx("Email")}
                value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })}
              />
              <input
                className="border p-2 rounded w-full" placeholder={tx("Nom complet")}
                value={invite.full_name} onChange={(e) => setInvite({ ...invite, full_name: e.target.value })}
              />
              <div>
                <p className="text-sm text-slate-600 mb-1">{tx("Rôles")}</p>
                <div className="flex flex-wrap gap-2">
                  {ROLES.map((r) => (
                    <label key={r} className="flex items-center gap-1 text-sm border rounded px-2 py-1">
                      <input
                        type="checkbox"
                        checked={invite.roles.includes(r)}
                        onChange={(e) => {
                          const rs = e.target.checked
                            ? [...invite.roles, r]
                            : invite.roles.filter((x) => x !== r);
                          setInvite({ ...invite, roles: rs });
                        }}
                      />
                      {r}
                    </label>
                  ))}
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button className="px-4 py-2" onClick={() => setInviteOpen(false)}>{tx("Annuler")}</button>
                <button className="bg-black text-white px-4 py-2 rounded" onClick={submitInvite}>{tx("Envoyer")}</button>
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}
