"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

/* Prix & promotions : listes de prix (période de validité, activation), saisie du prix
   public de chaque article (prix hors taxes en HTG + TCA), marge sur le dernier coût
   d'achat, coefficient sur coût pour remplir les prix manquants, promotions.
   Sans prix dans une liste active, un article ne peut pas être vendu en caisse. */

type PriceList = { id: string; name: string; valid_from: string | null; valid_to: string | null; is_active: boolean; item_count: number; is_valid_today: boolean };
type Row = {
  item_type: "medication" | "product"; item_id: string; name: string; code: string | null; detail: string | null;
  requires_prescription: boolean; price: number | null; tax_rate: number; last_cost: number | null; margin_pct: number | null;
  applied_price: number | null; applied_list: string | null; applied_from_other_list: boolean;
  promotion: { id: string; name: string; type: "percent" | "amount"; value: number; price_after: number | null } | null;
};
type Grid = { items: Row[]; total: number; page: number; pages: number; missing_total: number };
type Promo = {
  id: string; name: string; item_type: string; item_id: string; item_name: string | null; discount_type: "percent" | "amount";
  discount_value: number; valid_from: string | null; valid_to: string | null; is_active: boolean; running: boolean;
};

const num = (v: number) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 2 }).format(v);
const day = (s: string | null) => (s ? new Date(`${s}T12:00:00`).toLocaleDateString(locale()) : null);
const input = "w-full rounded border border-nx-line bg-nx-bg px-3 py-2 text-sm text-nx-ink outline-none focus:border-nx-cyan";
const btn = "rounded border border-nx-line px-3 py-1.5 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40";
const btnMain = "rounded bg-nx-cyan px-3 py-1.5 text-sm font-medium text-nx-bg hover:opacity-90 disabled:opacity-40";
const promoLabel = (t: string, v: number) => (t === "percent" ? `−${num(v)} %` : tx("−{0} HTG", num(v)));

export default function PrixPage() {
  const [lists, setLists] = useState<PriceList[]>([]);
  const [listId, setListId] = useState<string | null>(null);
  const [type, setType] = useState<"medication" | "product">("medication");
  const [q, setQ] = useState("");
  const [missing, setMissing] = useState(false);
  const [page, setPage] = useState(1);
  const [grid, setGrid] = useState<Grid | null>(null);
  const [promos, setPromos] = useState<Promo[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [modal, setModal] = useState<null | "list" | "coef" | { promoFor: Row }>(null);

  const loadLists = useCallback(async () => {
    const l = await apiFetch<PriceList[]>("/api/v1/pricing/price-lists");
    setLists(l);
    setListId((cur) => (cur && l.some((x) => x.id === cur) ? cur : (l.find((x) => x.is_valid_today) ?? l[0])?.id ?? null));
  }, []);
  const loadPromos = useCallback(() => apiFetch<Promo[]>("/api/v1/pricing/promotions").then(setPromos), []);
  const loadGrid = useCallback(async () => {
    if (!listId) { setGrid(null); return; }
    const p = new URLSearchParams({ item_type: type, page: String(page), size: "25" });
    if (q.trim()) p.set("q", q.trim());
    if (missing) p.set("missing", "true");
    setGrid(await apiFetch<Grid>(`/api/v1/pricing/price-lists/${listId}/grid?${p}`));
  }, [listId, type, q, missing, page]);

  useEffect(() => { loadLists().catch((e) => setErr(e.message)); loadPromos().catch(() => {}); }, [loadLists, loadPromos]);
  useEffect(() => { const t = setTimeout(() => loadGrid().catch((e) => setErr(e.message)), 200); return () => clearTimeout(t); }, [loadGrid]);
  useEffect(() => { setPage(1); }, [listId, type, q, missing]);

  const current = lists.find((l) => l.id === listId) ?? null;
  const refreshAll = async () => { await Promise.all([loadLists(), loadGrid(), loadPromos()]); };

  async function savePrice(r: Row, price: number | null, tax: number) {
    try {
      if (price === null) {
        await apiFetch(`/api/v1/pricing/price-lists/${listId}/items/${r.item_type}/${r.item_id}`, { method: "DELETE" });
      } else {
        await apiFetch(`/api/v1/pricing/price-lists/${listId}/items`, {
          method: "POST", body: JSON.stringify({ item_type: r.item_type, item_id: r.item_id, price, tax_rate: tax }),
        });
      }
      setErr(null); setMsg(tx("Prix de « {0} » enregistré.", r.name));
      await Promise.all([loadGrid(), loadLists()]);
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Caisse & Finance")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Prix & promotions")}</h1>
            <p className="text-sm text-nx-mute">{tx("Prix public hors taxes en HTG · un article sans prix ne peut pas être vendu en caisse")}</p>
          </div>
          <button className={btnMain} onClick={() => setModal("list")}>{tx("Nouvelle liste de prix")}</button>
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}
        {msg && <p className="rounded-lg border border-nx-ok/40 bg-nx-ok/10 px-4 py-2 text-sm text-nx-ok">{msg}</p>}

        <div className="grid gap-5 xl:grid-cols-4">
          <aside className="space-y-3">
            <div className="text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Listes de prix")}</div>
            {lists.length === 0 && <p className="text-sm text-nx-mute">{tx("Aucune liste. Créez « Prix public » pour commencer.")}</p>}
            {lists.map((l) => (
              <button key={l.id} onClick={() => setListId(l.id)}
                      className={`w-full rounded-xl border p-3 text-left text-sm transition ${l.id === listId ? "border-nx-cyan bg-nx-cyan/10" : "border-nx-line bg-nx-panel hover:border-nx-cyan/50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{l.name}</span>
                  {l.is_valid_today ? <span className="rounded border border-nx-ok/40 px-1.5 py-0.5 text-[10px] text-nx-ok">{tx("● appliquée")}</span>
                    : <span className="rounded border border-nx-line px-1.5 py-0.5 text-[10px] text-nx-mute">{l.is_active ? tx("hors période") : tx("désactivée")}</span>}
                </div>
                <div className="mt-1 text-xs text-nx-mute">
                  {l.item_count} {tx("prix ·")} {l.valid_from || l.valid_to ? `${day(l.valid_from) ?? "…"} → ${day(l.valid_to) ?? "…"}` : tx("sans limite de date")}
                </div>
              </button>
            ))}
            {current && <ListSettings key={current.id + current.is_active + current.name} list={current}
              onSaved={async (m) => { setMsg(m); setErr(null); await refreshAll(); }} onError={setErr} />}
            <p className="text-xs text-nx-mute">{tx("Si plusieurs listes s'appliquent le même jour, la plus récente l'emporte pour les articles qu'elle contient.")}</p>
          </aside>

          <section className="space-y-3 xl:col-span-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-lg border border-nx-line p-1 text-sm" role="tablist">
                {([["medication", tx("Médicaments")], ["product", tx("Autres produits")]] as const).map(([k, l]) => (
                  <button key={k} role="tab" aria-selected={type === k} onClick={() => setType(k)}
                          className={`rounded px-3 py-1.5 ${type === k ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>{l}</button>
                ))}
              </div>
              <input className={`${input} max-w-xs`} placeholder={tx("Rechercher (nom, code, code-barres)")} aria-label={tx("Rechercher un article")}
                     value={q} onChange={(e) => setQ(e.target.value)} />
              <label className="flex items-center gap-2 text-sm text-nx-mute">
                <input type="checkbox" checked={missing} onChange={(e) => setMissing(e.target.checked)} />
                {tx("Sans prix seulement")} {grid ? `(${grid.missing_total})` : ""}
              </label>
              <span className="flex-1" />
              <button className={btn} disabled={!listId} onClick={() => setModal("coef")}>{tx("Coefficient sur coût d'achat…")}</button>
            </div>

            {grid && grid.missing_total > 0 && !missing && (
              <p className="rounded-lg border border-nx-amber/40 bg-nx-amber/10 px-4 py-2 text-sm text-nx-amber">
                ▲ {grid.missing_total} {type === "medication" ? tx("médicament(s)") : "produit(s)"} {tx("sans prix dans cette liste.")}
              </p>
            )}

            <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                  <tr className="border-b border-nx-line">
                    <th className="px-4 py-3">{tx("Article")}</th><th className="text-right">{tx("Dernier coût")}</th>
                    <th className="w-36 text-right">{tx("Prix HT (HTG)")}</th><th className="w-20 text-right">{tx("TCA %")}</th>
                    <th className="text-right">{tx("Marge")}</th><th className="text-right">{tx("Prix TTC")}</th><th className="px-4">{tx("Promotion")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-nx-line">
                  {grid?.items.map((r) => <PriceRow key={r.item_id} r={r} onSave={savePrice} onPromo={() => setModal({ promoFor: r })} />)}
                  {grid && grid.items.length === 0 && <tr><td colSpan={7} className="px-4 py-4 text-nx-mute">{tx("Aucun article.")}</td></tr>}
                  {!listId && <tr><td colSpan={7} className="px-4 py-4 text-nx-mute">{tx("Créez ou choisissez une liste de prix.")}</td></tr>}
                </tbody>
              </table>
            </div>
            {grid && grid.pages > 1 && (
              <div className="flex items-center justify-end gap-2 text-sm text-nx-mute">
                <button className={btn} disabled={page <= 1} onClick={() => setPage(page - 1)}>{tx("Précédent")}</button>
                <span>{tx("Page")} {grid.page} / {grid.pages} · {grid.total} article(s)</span>
                <button className={btn} disabled={page >= grid.pages} onClick={() => setPage(page + 1)}>{tx("Suivant")}</button>
              </div>
            )}
            <p className="text-xs text-nx-mute">
              {tx("Saisissez le prix puis Entrée (ou quittez le champ) pour l'enregistrer ; videz le champ pour retirer le prix de la liste. La marge est calculée sur le prix hors taxes et le coût du lot le plus récent. Chaque modification est tracée dans l'audit.")}
            </p>

            <Promotions promos={promos} onToggle={async (p) => {
              try {
                await apiFetch(`/api/v1/pricing/promotions/${p.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !p.is_active }) });
                setMsg(p.is_active ? tx("Promotion arrêtée.") : tx("Promotion réactivée.")); setErr(null); await refreshAll();
              } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
            }} />
          </section>
        </div>

        {modal === "list" && <NewListModal onClose={() => setModal(null)} onDone={async (id) => {
          setModal(null); setMsg(tx("Liste de prix créée.")); await loadLists(); setListId(id);
        }} />}
        {modal === "coef" && listId && <CoefModal listId={listId} type={type} onClose={() => setModal(null)} onDone={async (m) => {
          setModal(null); setMsg(m); await refreshAll();
        }} />}
        {modal && typeof modal === "object" && <PromoModal row={modal.promoFor} onClose={() => setModal(null)} onDone={async () => {
          setModal(null); setMsg(tx("Promotion créée.")); await refreshAll();
        }} />}
      </div>
    </AppShell>
  );
}

function PriceRow({ r, onSave, onPromo }: { r: Row; onSave: (r: Row, price: number | null, tax: number) => Promise<void>; onPromo: () => void }) {
  const [price, setPrice] = useState(r.price === null ? "" : String(r.price));
  const [tax, setTax] = useState(String(r.tax_rate));
  useEffect(() => { setPrice(r.price === null ? "" : String(r.price)); setTax(String(r.tax_rate)); }, [r.price, r.tax_rate]);

  const p = price.trim() === "" ? null : Number(price.replace(",", "."));
  const t = Number(tax.replace(",", ".")) || 0;
  const dirty = p !== r.price || t !== r.tax_rate;
  const valid = p === null || (Number.isFinite(p) && p >= 0);
  const margin = p && r.last_cost !== null ? ((p - r.last_cost) / p) * 100 : null;
  const commit = () => { if (dirty && valid && !(p === null && r.price === null)) onSave(r, p, t); };
  const key = (e: React.KeyboardEvent) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); };

  return (
    <tr>
      <td className="px-4 py-2">
        <div className="font-medium">{r.name}</div>
        <div className="text-xs text-nx-mute">{[r.code, r.detail].filter(Boolean).join(" · ")}{r.requires_prescription ? tx(" · sur ordonnance") : ""}</div>
        {r.applied_from_other_list && <div className="text-[11px] text-nx-amber">{tx("prix appliqué aujourd'hui :")} {num(r.applied_price!)} {tx("HTG (liste «")} {r.applied_list} »)</div>}
      </td>
      <td className="text-right tabular-nums text-nx-mute">{r.last_cost === null ? "—" : num(r.last_cost)}</td>
      <td className="py-2 text-right">
        <input aria-label={tx("Prix de {0}", r.name)} inputMode="decimal" value={price} placeholder={tx("Sans prix")}
               onChange={(e) => setPrice(e.target.value)} onBlur={commit} onKeyDown={key}
               className={`w-28 rounded border bg-nx-bg px-2 py-1 text-right tabular-nums outline-none focus:border-nx-cyan ${!valid ? "border-nx-hot" : r.price === null ? "border-nx-amber/60 placeholder:text-nx-amber/70" : "border-nx-line"}`} />
      </td>
      <td className="text-right">
        <input aria-label={tx("TCA de {0}", r.name)} inputMode="decimal" value={tax} onChange={(e) => setTax(e.target.value)} onBlur={commit} onKeyDown={key}
               className="w-14 rounded border border-nx-line bg-nx-bg px-2 py-1 text-right tabular-nums outline-none focus:border-nx-cyan" />
      </td>
      <td className={`whitespace-nowrap text-right tabular-nums ${margin === null ? "text-nx-mute" : margin < 10 ? "text-nx-hot" : ""}`}>
        {margin === null ? "—" : `${num(Math.round(margin * 10) / 10)} %`}
      </td>
      <td className="text-right tabular-nums">{p !== null && valid ? `${num(Math.round(p * (1 + t / 100) * 100) / 100)}` : "—"}</td>
      <td className="px-4">
        {r.promotion ? (
          <span className="whitespace-nowrap rounded border border-nx-cyan/40 px-2 py-0.5 text-xs text-nx-cyan" title={r.promotion.name}>
            {promoLabel(r.promotion.type, r.promotion.value)}{r.promotion.price_after !== null ? ` → ${num(r.promotion.price_after)}` : ""}
          </span>
        ) : (
          <button className="text-xs text-nx-mute hover:text-nx-cyan" onClick={onPromo}>{tx("+ promo")}</button>
        )}
      </td>
    </tr>
  );
}

function ListSettings({ list, onSaved, onError }: { list: PriceList; onSaved: (m: string) => Promise<void>; onError: (m: string) => void }) {
  const [f, setF] = useState({ name: list.name, valid_from: list.valid_from ?? "", valid_to: list.valid_to ?? "" });
  async function patch(body: object, m: string) {
    try { await apiFetch(`/api/v1/pricing/price-lists/${list.id}`, { method: "PATCH", body: JSON.stringify(body) }); await onSaved(m); }
    catch (e: any) { onError(e?.message ?? tx("Erreur")); }
  }
  return (
    <div className="space-y-2 rounded-xl border border-nx-line bg-nx-panel p-3 text-sm">
      <div className="text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Paramètres de la liste")}</div>
      <input className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} aria-label={tx("Nom de la liste")} />
      <div className="grid grid-cols-2 gap-2">
        <label className="text-xs text-nx-mute">{tx("Du")}<input type="date" className={input} value={f.valid_from} onChange={(e) => setF({ ...f, valid_from: e.target.value })} /></label>
        <label className="text-xs text-nx-mute">{tx("Au")}<input type="date" className={input} value={f.valid_to} onChange={(e) => setF({ ...f, valid_to: e.target.value })} /></label>
      </div>
      <div className="flex flex-wrap gap-2">
        <button className={btn} onClick={() => patch({ name: f.name, valid_from: f.valid_from || null, valid_to: f.valid_to || null }, tx("Liste mise à jour."))}>{tx("Enregistrer")}</button>
        <button className={btn} onClick={() => patch({ is_active: !list.is_active }, list.is_active ? tx("Liste désactivée.") : tx("Liste activée."))}>
          {list.is_active ? tx("Désactiver") : tx("Activer")}
        </button>
      </div>
    </div>
  );
}

function Promotions({ promos, onToggle }: { promos: Promo[]; onToggle: (p: Promo) => void }) {
  return (
    <div className="rounded-xl border border-nx-line bg-nx-panel p-4">
      <div className="mb-2 text-xs uppercase tracking-[0.15em] text-nx-mute">{tx("Promotions")}</div>
      {promos.length === 0 ? <p className="text-sm text-nx-mute">{tx("Aucune promotion. Utilisez « + promo » sur une ligne.")}</p> : (
        <ul className="divide-y divide-nx-line text-sm">
          {promos.map((p) => (
            <li key={p.id} className={`flex flex-wrap items-center justify-between gap-2 py-2 ${p.is_active ? "" : "opacity-50"}`}>
              <div>
                <span className="font-medium">{p.item_name ?? tx("Article supprimé")}</span>
                <span className="ml-2 text-nx-cyan">{promoLabel(p.discount_type, p.discount_value)}</span>
                <span className="ml-2 text-nx-mute">{p.name}</span>
                <div className="text-xs text-nx-mute">
                  {p.valid_from || p.valid_to ? `${day(p.valid_from) ?? "…"} → ${day(p.valid_to) ?? "…"}` : tx("sans limite de date")}
                  {" · "}{p.running ? <span className="text-nx-ok">{tx("en cours")}</span> : p.is_active ? tx("hors période") : tx("arrêtée")}
                </div>
              </div>
              <button className={btn} onClick={() => onToggle(p)}>{p.is_active ? tx("Arrêter") : tx("Réactiver")}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function NewListModal({ onClose, onDone }: { onClose: () => void; onDone: (id: string) => void }) {
  const [f, setF] = useState({ name: tx("Prix public"), valid_from: "", valid_to: "" });
  const [err, setErr] = useState<string | null>(null);
  return (
    <Modal title={tx("Nouvelle liste de prix")} onClose={onClose}>
      {err && <p className="mb-3 text-sm text-nx-hot">{err}</p>}
      <div className="space-y-3 text-sm">
        <label className="block">{tx("Nom")}<input className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">{tx("Valable du (facultatif)")}<input type="date" className={input} value={f.valid_from} onChange={(e) => setF({ ...f, valid_from: e.target.value })} /></label>
          <label className="block">{tx("au (facultatif)")}<input type="date" className={input} value={f.valid_to} onChange={(e) => setF({ ...f, valid_to: e.target.value })} /></label>
        </div>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
        <button className={btnMain} disabled={!f.name.trim()} onClick={async () => {
          try {
            const r = await apiFetch<{ id: string }>("/api/v1/pricing/price-lists", { method: "POST",
              body: JSON.stringify({ name: f.name.trim(), valid_from: f.valid_from || null, valid_to: f.valid_to || null }) });
            onDone(r.id);
          } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
        }}>{tx("Créer")}</button>
      </div>
    </Modal>
  );
}

function CoefModal({ listId, type, onClose, onDone }: { listId: string; type: string; onClose: () => void; onDone: (m: string) => void }) {
  const [f, setF] = useState({ coefficient: "1.6", rounding: "5", only_missing: true, scope: type });
  const [err, setErr] = useState<string | null>(null);
  const c = Number(f.coefficient.replace(",", "."));
  return (
    <Modal title={tx("Coefficient sur le coût d'achat")} onClose={onClose}>
      <p className="mb-3 text-sm text-nx-mute">{tx("Prix HT = dernier coût d'achat × coefficient, arrondi. Les articles sans coût connu sont ignorés.")}</p>
      {err && <p className="mb-3 text-sm text-nx-hot">{err}</p>}
      <div className="grid gap-3 text-sm sm:grid-cols-2">
        <label className="block">{tx("Coefficient")}<input className={input} inputMode="decimal" value={f.coefficient} onChange={(e) => setF({ ...f, coefficient: e.target.value })} /></label>
        <label className="block">{tx("Arrondi (HTG)")}
          <select className={input} value={f.rounding} onChange={(e) => setF({ ...f, rounding: e.target.value })}>
            {["0", "1", "5", "10", "25"].map((v) => <option key={v} value={v}>{v === "0" ? "aucun" : tx("à {0} HTG", v)}</option>)}
          </select>
        </label>
        <label className="block">{tx("Articles")}
          <select className={input} value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })}>
            <option value="medication">{tx("Médicaments")}</option><option value="product">{tx("Autres produits")}</option><option value="">{tx("Tous")}</option>
          </select>
        </label>
        <label className="flex items-center gap-2 self-end pb-2">
          <input type="checkbox" checked={f.only_missing} onChange={(e) => setF({ ...f, only_missing: e.target.checked })} />
          {tx("Seulement les articles sans prix")}
        </label>
      </div>
      {!f.only_missing && <p className="mt-3 text-sm text-nx-amber">{tx("▲ Les prix déjà saisis seront remplacés.")}</p>}
      <div className="mt-4 flex justify-end gap-2">
        <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
        <button className={btnMain} disabled={!(c > 1)} onClick={async () => {
          try {
            const r = await apiFetch<{ updated: number; skipped_without_cost: number }>(`/api/v1/pricing/price-lists/${listId}/apply-coefficient`, {
              method: "POST", body: JSON.stringify({ coefficient: c, rounding: Number(f.rounding), only_missing: f.only_missing, item_type: f.scope || null }) });
            onDone(tx("{0} prix calculé(s){1}.", r.updated, r.skipped_without_cost ? `, ${r.skipped_without_cost} article(s) ignoré(s) faute de coût d'achat` : ""));
          } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
        }}>{tx("Appliquer")}</button>
      </div>
    </Modal>
  );
}

function PromoModal({ row, onClose, onDone }: { row: Row; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ name: tx("Promotion"), discount_type: "percent", discount_value: "10", valid_from: "", valid_to: "" });
  const [err, setErr] = useState<string | null>(null);
  const v = Number(f.discount_value.replace(",", "."));
  const base = row.applied_price ?? row.price;
  const after = base === null || !(v > 0) ? null : f.discount_type === "percent" ? base * (1 - v / 100) : Math.max(0, base - v);
  return (
    <Modal title={tx("Promotion · {0}", row.name)} onClose={onClose}>
      {err && <p className="mb-3 text-sm text-nx-hot">{err}</p>}
      <div className="grid gap-3 text-sm sm:grid-cols-2">
        <label className="block sm:col-span-2">{tx("Nom")}<input className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="block">{tx("Type")}
          <select className={input} value={f.discount_type} onChange={(e) => setF({ ...f, discount_type: e.target.value })}>
            <option value="percent">{tx("Pourcentage")}</option><option value="amount">{tx("Montant par unité (HTG)")}</option>
          </select>
        </label>
        <label className="block">{tx("Valeur")}<input className={input} inputMode="decimal" value={f.discount_value} onChange={(e) => setF({ ...f, discount_value: e.target.value })} /></label>
        <label className="block">{tx("Du (facultatif)")}<input type="date" className={input} value={f.valid_from} onChange={(e) => setF({ ...f, valid_from: e.target.value })} /></label>
        <label className="block">{tx("Au (facultatif)")}<input type="date" className={input} value={f.valid_to} onChange={(e) => setF({ ...f, valid_to: e.target.value })} /></label>
      </div>
      <p className="mt-3 text-sm text-nx-mute">
        {base === null ? tx("▲ Cet article n'a pas encore de prix appliqué.") : tx("Prix HT : {0} HTG → {1} HTG", num(base), after === null ? "—" : num(Math.round(after * 100) / 100))}
      </p>
      <div className="mt-4 flex justify-end gap-2">
        <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
        <button className={btnMain} disabled={!(v > 0) || !f.name.trim()} onClick={async () => {
          try {
            await apiFetch("/api/v1/pricing/promotions", { method: "POST", body: JSON.stringify({
              name: f.name.trim(), item_type: row.item_type, item_id: row.item_id, discount_type: f.discount_type,
              discount_value: v, valid_from: f.valid_from || null, valid_to: f.valid_to || null }) });
            onDone();
          } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
        }}>{tx("Créer la promotion")}</button>
      </div>
    </Modal>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={title} className="w-full max-w-lg rounded-xl border border-nx-line bg-nx-panel p-5 text-nx-ink" onClick={(e) => e.stopPropagation()}>
        <h3 className="mb-3 text-lg font-semibold">{title}</h3>
        {children}
      </div>
    </div>
  );
}
