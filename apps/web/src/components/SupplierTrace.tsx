"use client";
import { tx, locale } from "@/lib/i18n";
import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch } from "@/lib/api";

/* Traçabilité fournisseur d'un article : pastilles pour les listes,
   filtre par fournisseur, et panneau de détail des lots par fournisseur. */

export type SupplierRef = { id: string; name: string };

type Lot = {
  batch_id: string; lot_number: string; expiry_date: string; status: string;
  unit_cost: number | null; quantity_on_hand: number;
  purchase_order_number: string | null; received_at: string | null;
};
type Group = {
  supplier_id: string | null; supplier_name: string | null; lots_count: number;
  quantity_on_hand: number; last_received_at: string | null; lots: Lot[];
};

const fmtDate = (iso: string) =>
  new Date(iso + "T00:00:00").toLocaleDateString(locale(), { day: "2-digit", month: "short", year: "numeric" });
const fmtQty = (n: number) => n.toLocaleString(locale(), { maximumFractionDigits: 2 });

export function SupplierChips({ suppliers, defaultSupplier, onOpen }: {
  suppliers: SupplierRef[]; defaultSupplier?: SupplierRef | null; onOpen: () => void;
}) {
  // Pastilles pleines : fournisseurs réels (lots reçus). Pastille pointillée : fournisseur
  // habituel saisi sur la fiche, affiché s'il ne figure pas déjà parmi les lots.
  const extraDefault = defaultSupplier && !suppliers.some((s) => s.id === defaultSupplier.id) ? defaultSupplier : null;
  if (!suppliers.length && !extraDefault) {
    return (
      <button onClick={onOpen} className="text-xs text-nx-mute hover:text-nx-cyan" title={tx("Voir les lots")}>
        {tx("Non renseigné")}
      </button>
    );
  }
  const shown = suppliers.slice(0, 2);
  const more = suppliers.length - shown.length;
  return (
    <button onClick={onOpen} className="flex flex-wrap items-center gap-1 text-left" title={tx("Voir les lots par fournisseur")}>
      {shown.map((s) => (
        <span key={s.id} className="whitespace-nowrap rounded-full border border-nx-cyan/40 bg-nx-cyan/10 px-2 py-0.5 text-xs text-nx-ink hover:border-nx-cyan">
          {s.name}
        </span>
      ))}
      {more > 0 && <span className="text-xs text-nx-cyan">+{more}</span>}
      {extraDefault && (
        <span className="inline-flex items-center gap-1" title={tx("Fournisseur habituel (fiche article)")}>
          <span className="whitespace-nowrap rounded-full border border-dashed border-nx-mute/60 px-2 py-0.5 text-xs text-nx-ink">
            {extraDefault.name}
          </span>
          <span className="text-[10px] uppercase tracking-wider text-nx-mute">habituel</span>
        </span>
      )}
    </button>
  );
}

export function useSuppliers() {
  const [suppliers, setSuppliers] = useState<SupplierRef[]>([]);
  useEffect(() => {
    apiFetch<{ items: SupplierRef[] }>("/api/v1/suppliers?size=200&sort=name")
      .then((r) => setSuppliers(r.items))
      .catch(() => setSuppliers([]));
  }, []);
  return suppliers;
}

export function SupplierFilter({ suppliers, value, onChange }: {
  suppliers: SupplierRef[]; value: string; onChange: (v: string) => void;
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label={tx("Filtrer par fournisseur")}
      className="rounded border px-3 py-2 text-sm"
    >
      <option value="">{tx("Tous les fournisseurs")}</option>
      {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </select>
  );
}

export function SupplierDrawer({ resource, item, onClose }: {
  resource: "medications" | "products";
  item: { id: string; name: string } | null;
  onClose: () => void;
}) {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!item) return;
    setGroups(null); setErr(null);
    apiFetch<Group[]>(`/api/v1/${resource}/${item.id}/suppliers`)
      .then(setGroups)
      .catch((e) => setErr(e?.message ?? tx("Erreur")));
  }, [resource, item]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!item) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" onClick={onClose}>
      <aside
        role="dialog"
        aria-label={tx("Fournisseurs de {0}", item.name)}
        onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-xl overflow-y-auto border-l border-nx-line bg-nx-panel p-6 text-nx-ink shadow-glow"
      >
        <div className="mb-5 flex items-start justify-between gap-4">
          <div>
            <div className="text-[10px] uppercase tracking-[0.18em] text-nx-mute">{tx("Traçabilité fournisseurs")}</div>
            <h2 className="mt-1 text-xl font-semibold">{item.name}</h2>
          </div>
          <button onClick={onClose} className="text-nx-mute hover:text-nx-ink" aria-label={tx("Fermer")}>✕</button>
        </div>

        {err && <p className="rounded border border-nx-hot/50 px-3 py-2 text-sm text-nx-hot">{err}</p>}
        {!groups && !err && <p className="text-sm text-nx-mute">{tx("Chargement…")}</p>}
        {groups && groups.length === 0 && (
          <p className="text-sm text-nx-mute">{tx("Aucun lot enregistré pour cet article : le fournisseur apparaîtra à la première réception de commande.")}</p>
        )}

        <div className="space-y-4">
          {groups?.map((g) => (
            <section key={g.supplier_id ?? "none"} className="rounded-xl border border-nx-line bg-nx-panel2 p-4">
              <header className="mb-3 flex items-baseline justify-between gap-3">
                <h3 className={`font-semibold ${g.supplier_name ? "" : "text-nx-amber"}`}>
                  {g.supplier_name ?? tx("Fournisseur non renseigné")}
                </h3>
                <span className="text-xs text-nx-mute">
                  {g.lots_count} lot{g.lots_count > 1 ? "s" : ""} · {fmtQty(g.quantity_on_hand)} {tx("en stock")}
                  {g.last_received_at && <> {tx("· dernière réception")} {fmtDate(g.last_received_at)}</>}
                </span>
              </header>
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[10px] uppercase tracking-[0.14em] text-nx-mute">
                    <th className="pb-2 font-medium">{tx("Lot")}</th>
                    <th className="pb-2 font-medium">{tx("Commande")}</th>
                    <th className="pb-2 font-medium">{tx("Péremption")}</th>
                    <th className="pb-2 text-right font-medium">{tx("Stock")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-line/60">
                  {g.lots.map((l) => (
                    <tr key={l.batch_id}>
                      <td className="py-2">
                        <Link href={`/batches?lot=${encodeURIComponent(l.lot_number)}`} className="font-mono text-[13px] text-nx-cyan hover:underline">
                          {l.lot_number}
                        </Link>
                      </td>
                      <td className="py-2">
                        {l.purchase_order_number ?? <span className="text-xs text-nx-mute">{tx("Saisie manuelle")}</span>}
                        {l.received_at && <div className="text-xs text-nx-mute">{tx("reçu le")} {fmtDate(l.received_at)}</div>}
                      </td>
                      <td className="whitespace-nowrap py-2 tabular-nums">{fmtDate(l.expiry_date)}</td>
                      <td className="py-2 text-right tabular-nums">{fmtQty(l.quantity_on_hand)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ))}
        </div>
      </aside>
    </div>
  );
}

export function SupplierSelect({ suppliers, value, onChange }: {
  suppliers: SupplierRef[]; value: string | null | undefined; onChange: (v: string | null) => void;
}) {
  return (
    <label className="block text-sm">
      <span className="text-slate-600">{tx("Fournisseur habituel")}</span>
      <select
        className="mt-1 w-full rounded border p-2"
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value || null)}
      >
        <option value="">{tx("— Aucun —")}</option>
        {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      <span className="mt-1 block text-xs text-slate-500">
        {tx("Le fournisseur réel de chaque boîte reste celui de son lot, enregistré à la réception de la commande.")}
      </span>
    </label>
  );
}
