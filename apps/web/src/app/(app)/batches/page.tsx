"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

/* Lots & Péremptions, avec traçabilité : de quel distributeur vient chaque lot.
   Le fournisseur est enregistré à la réception d'une commande d'achat ;
   pour un lot saisi à la main, il peut être renseigné ici (action tracée dans l'audit). */

type Batch = {
  id: string;
  item_type: string;
  lot_number: string;
  item_name: string | null;
  expiry_date: string;
  status: string;
  unit_cost: number | null;
  supplier_id: string | null;
  supplier_name: string | null;
  purchase_order_number: string | null;
  received_at: string | null;
};
type Supplier = { id: string; name: string };
type PageData<T> = { items: T[]; total: number; page: number; pages: number };

const STATUS: Record<string, string> = {
  active: tx("Actif"), quarantine: tx("Quarantaine"), expired: tx("Périmé"), recalled: tx("Rappelé"),
};

function daysLeft(iso: string) {
  const d = new Date(iso + "T00:00:00");
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d.getTime() - today.getTime()) / 86_400_000);
}

function fmtDate(iso: string) {
  return new Date(iso + "T00:00:00").toLocaleDateString(locale(), { day: "2-digit", month: "short", year: "numeric" });
}

export default function BatchesPage() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [data, setData] = useState<PageData<Batch> | null>(null);
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [supplier, setSupplier] = useState(""); // "" = tous, "none" = sans fournisseur, sinon id
  const [sort, setSort] = useState("expiry_date");
  const [dir, setDir] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  // Lien direct : /batches?lot=L27345 (depuis le scanner ou une alerte)
  useEffect(() => {
    const lot = new URLSearchParams(window.location.search).get("lot");
    if (lot) { setQ(lot); setTerm(lot); }
    apiFetch<PageData<Supplier>>("/api/v1/suppliers?size=200&sort=name")
      .then((r) => setSuppliers(r.items))
      .catch(() => setSuppliers([]));
  }, []);

  // Recherche différée pendant la frappe
  useEffect(() => {
    const t = setTimeout(() => setTerm(q.trim()), 300);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => { setPage(1); }, [term, supplier, sort, dir]);

  const load = useCallback(async () => {
    setLoading(true);
    const p = new URLSearchParams({ sort, dir, page: String(page), size: "25" });
    if (term) p.set("q", term);
    if (supplier === "none") p.set("no_supplier", "true");
    else if (supplier) p.set("supplier_id", supplier);
    try {
      setData(await apiFetch<PageData<Batch>>(`/api/v1/batches?${p.toString()}`));
      setErr(null);
    } catch (e: any) {
      setErr(e?.message ?? tx("Erreur"));
    } finally {
      setLoading(false);
    }
  }, [term, supplier, sort, dir, page]);

  useEffect(() => { load(); }, [load]);

  async function assign(b: Batch, supplierId: string) {
    if (!supplierId) return;
    try {
      await apiFetch(`/api/v1/batches/${b.id}`, { method: "PATCH", body: JSON.stringify({ supplier_id: supplierId }) });
      await load();
    } catch (e: any) {
      setErr(e?.message ?? tx("Erreur"));
    }
  }

  function toggleSort(col: string) {
    if (sort === col) setDir(dir === "asc" ? "desc" : "asc");
    else { setSort(col); setDir("asc"); }
  }

  const Th = ({ col, label, right }: { col?: string; label: string; right?: boolean }) => (
    <th className={`px-4 py-3 text-[10px] font-medium uppercase tracking-[0.16em] text-nx-mute ${right ? "text-right" : "text-left"}`}>
      {col ? (
        <button onClick={() => toggleSort(col)} className="inline-flex items-center gap-1 uppercase hover:text-nx-ink">
          {label}
          {sort === col && <span className="text-nx-cyan">{dir === "asc" ? "▲" : "▼"}</span>}
        </button>
      ) : label}
    </th>
  );

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-8 text-nx-ink">
        <header>
          <h1 className="text-3xl font-semibold tracking-tight">{tx("Lots & Péremptions")}</h1>
          <p className="mt-1 text-sm text-nx-mute">
            {tx("Traçabilité : retrouvez le distributeur d'un médicament à partir du numéro de lot inscrit sur la boîte.")}
          </p>
        </header>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[280px] flex-1">
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={tx("N° de lot, médicament ou fournisseur…")}
              aria-label={tx("Rechercher un lot")}
              className="w-full rounded-lg border border-nx-line bg-nx-panel px-4 py-2.5 text-sm text-nx-ink placeholder:text-nx-mute focus:border-nx-cyan focus:outline-none focus:shadow-glow"
            />
          </div>
          <select
            value={supplier}
            onChange={(e) => setSupplier(e.target.value)}
            aria-label={tx("Filtrer par fournisseur")}
            className="rounded-lg border border-nx-line bg-nx-panel px-3 py-2.5 text-sm text-nx-ink focus:border-nx-cyan focus:outline-none"
          >
            <option value="">{tx("Tous les fournisseurs")}</option>
            <option value="none">{tx("Sans fournisseur renseigné")}</option>
            {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <span className="text-sm text-nx-mute">{data ? `${data.total} lot${data.total > 1 ? "s" : ""}` : ""}</span>
        </div>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}

        <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
          <table className="w-full text-sm">
            <thead className="border-b border-nx-line">
              <tr>
                <Th col="lot_number" label={tx("Lot")} />
                <Th col="item_name" label={tx("Article")} />
                <Th col="supplier_name" label={tx("Fournisseur")} />
                <Th label={tx("Commande d'origine")} />
                <Th col="expiry_date" label={tx("Péremption")} />
                <Th col="status" label={tx("Statut")} />
                <Th label={tx("Coût unitaire")} right />
              </tr>
            </thead>
            <tbody className="divide-y divide-nx-line/60">
              {loading && !data && (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-nx-mute">{tx("Chargement…")}</td></tr>
              )}
              {data && data.items.length === 0 && (
                <tr><td colSpan={7} className="px-4 py-8 text-center text-nx-mute">{tx("Aucun lot ne correspond.")}</td></tr>
              )}
              {data?.items.map((b) => {
                const d = daysLeft(b.expiry_date);
                const tone = d < 0 ? "text-nx-hot" : d <= 60 ? "text-nx-amber" : "text-nx-ink";
                return (
                  <tr key={b.id} className="hover:bg-nx-panel2">
                    <td className="whitespace-nowrap px-4 py-3 font-mono text-[13px] text-nx-cyan">{b.lot_number}</td>
                    <td className="px-4 py-3">
                      {b.item_name ?? "—"}
                      <div className="text-xs text-nx-mute">{b.item_type === "medication" ? tx("Médicament") : tx("Produit")}</div>
                    </td>
                    <td className="px-4 py-3">
                      {b.supplier_name ? (
                        <span className="font-medium">{b.supplier_name}</span>
                      ) : (
                        <div className="flex items-center gap-2">
                          <span className="whitespace-nowrap rounded border border-nx-amber/50 px-1.5 py-0.5 text-[11px] text-nx-amber">{tx("Non renseigné")}</span>
                          {!b.purchase_order_number && suppliers.length > 0 && (
                            <select
                              defaultValue=""
                              onChange={(e) => assign(b, e.target.value)}
                              aria-label={tx("Renseigner le fournisseur du lot {0}", b.lot_number)}
                              className="rounded border border-nx-line bg-nx-panel2 px-2 py-1 text-xs text-nx-ink"
                            >
                              <option value="" disabled>{tx("Renseigner…")}</option>
                              {suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                            </select>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {b.purchase_order_number ? (
                        <>
                          <span className="font-mono text-[13px]">{b.purchase_order_number}</span>
                          {b.received_at && <div className="whitespace-nowrap text-xs text-nx-mute">{tx("reçu le")} {fmtDate(b.received_at)}</div>}
                        </>
                      ) : (
                        <span className="text-xs text-nx-mute">{tx("Saisie manuelle")}</span>
                      )}
                    </td>
                    <td className={`whitespace-nowrap px-4 py-3 tabular-nums ${tone}`}>
                      {fmtDate(b.expiry_date)}
                      <div className="text-xs text-nx-mute">{d < 0 ? tx("périmé depuis {0} j", -d) : `J-${d}`}</div>
                    </td>
                    <td className="px-4 py-3">{STATUS[b.status] ?? b.status}</td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {b.unit_cost != null ? `${Number(b.unit_cost).toLocaleString(locale(), { maximumFractionDigits: 2 })} HTG` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {data && data.pages > 1 && (
          <div className="flex items-center justify-end gap-3 text-sm text-nx-mute">
            <button disabled={page <= 1} onClick={() => setPage(page - 1)}
                    className="rounded border border-nx-line px-3 py-1.5 hover:text-nx-ink disabled:opacity-40">{tx("Précédent")}</button>
            <span>{tx("Page")} {page} / {data.pages}</span>
            <button disabled={page >= data.pages} onClick={() => setPage(page + 1)}
                    className="rounded border border-nx-line px-3 py-1.5 hover:text-nx-ink disabled:opacity-40">{tx("Suivant")}</button>
          </div>
        )}
      </div>
    </AppShell>
  );
}
