"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

/* Caisse : ouverture de session (fonds de caisse), vente au comptoir
   (recherche ou scan, panier, encaissement), mouvements d'espèces et clôture
   avec comptage. Montants en HTG ; équivalent USD au taux du jour. */

type Register = { id: string; name: string; is_open: boolean };
type Warehouse = { id: string; name: string; code: string };
type Summary = {
  sales_total: number; sales_count: number; voided_count: number;
  payments: { method: string; amount: number }[];
  cash_in: number; cash_out: number; expected_cash: number;
};
type CashSession = {
  id: string; register_id: string; register_name: string | null; warehouse_id: string | null;
  status: string; opened_by_name: string | null; opened_at: string; opening_float: number;
  summary: Summary | null;
};
type CatalogItem = {
  item_type: "medication" | "product"; item_id: string; name: string; code: string | null;
  barcode: string | null; strength: string | null; unit_price: number; tax_rate: number;
  promotion: { name: string; type: "percent" | "amount"; value: number } | null;
  available: number; requires_prescription: boolean; is_controlled: boolean; exact_barcode: boolean;
};
type CartLine = CatalogItem & { quantity: number };
type Method = "cash" | "mobile" | "card";

const htg = (v: number) => `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(v)} HTG`;
const usd = (v: number) => `$${new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v)}`;
const METHOD_LABEL: Record<string, string> = {
  cash: "Espèces", mobile: "MonCash / NatCash", card: "Carte", insurance: "Assurance",
};

/** Même calcul que le serveur (pos_service) : HT + TVA − promotions. */
function lineAmounts(l: CartLine) {
  const base = l.unit_price * l.quantity;
  const tax = (base * l.tax_rate) / 100;
  let promo = 0;
  if (l.promotion?.type === "percent") promo = Math.round(base * l.promotion.value) / 100;
  if (l.promotion?.type === "amount") promo = Math.min(base, l.promotion.value * l.quantity);
  return { base, tax, promo, total: base + tax - promo };
}

const needsRx = (i: CatalogItem) => i.item_type === "medication" && (i.requires_prescription || i.is_controlled);

export default function CaissePage() {
  const [registers, setRegisters] = useState<Register[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [sessions, setSessions] = useState<CashSession[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [rate, setRate] = useState(131);
  const [err, setErr] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  const refreshSessions = useCallback(async () => {
    const s = await apiFetch<CashSession[]>("/api/v1/cash/sessions/current");
    setSessions(s);
    return s;
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const [regs, whs, s] = await Promise.all([
          apiFetch<Register[]>("/api/v1/cash/registers"),
          apiFetch<{ items: Warehouse[] }>("/api/v1/warehouses?size=100").then((r) => r.items).catch(() => []),
          refreshSessions(),
        ]);
        setRegisters(regs); setWarehouses(whs);
        const saved = typeof window !== "undefined" ? localStorage.getItem("nx_cash_session") : null;
        setSessionId(s.find((x) => x.id === saved)?.id ?? (s.length === 1 ? s[0].id : null));
        apiFetch<{ htg_per_usd: number }>("/api/v1/dashboard/exchange-rate").then((r) => setRate(r.htg_per_usd)).catch(() => {});
      } catch (e: any) {
        setErr(e?.message ?? "Erreur");
      } finally {
        setLoaded(true);
      }
    })();
  }, [refreshSessions]);

  useEffect(() => {
    if (sessionId) localStorage.setItem("nx_cash_session", sessionId);
  }, [sessionId]);

  const session = sessions.find((s) => s.id === sessionId) ?? null;

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">Caisse &amp; Finance</div>
            <h1 className="text-3xl font-semibold tracking-tight">Caisse</h1>
          </div>
          {sessions.length > 0 && (
            <div className="flex items-center gap-2 text-sm">
              <span className="text-nx-mute">Session :</span>
              <select value={sessionId ?? ""} onChange={(e) => setSessionId(e.target.value || null)}
                      className="rounded-lg border border-nx-line px-3 py-2" aria-label="Session de caisse">
                <option value="">Ouvrir une autre caisse…</option>
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>{s.register_name} · {s.opened_by_name}</option>
                ))}
              </select>
            </div>
          )}
        </header>

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}

        {loaded && !session && (
          <OpenSession
            registers={registers.filter((r) => !sessions.some((s) => s.register_id === r.id))}
            warehouses={warehouses}
            onOpened={async (s) => { await refreshSessions(); setSessionId(s.id); }}
          />
        )}

        {session && (
          <Till session={session} rate={rate} onChanged={refreshSessions}
                onClosed={async () => { localStorage.removeItem("nx_cash_session"); setSessionId(null); await refreshSessions(); }} />
        )}
      </div>
    </AppShell>
  );
}

/* ---------------------------------------------------------------- ouverture */

function OpenSession({ registers, warehouses, onOpened }: {
  registers: Register[]; warehouses: Warehouse[]; onOpened: (s: CashSession) => void;
}) {
  const [registerId, setRegisterId] = useState("");
  const [warehouseId, setWarehouseId] = useState("");
  const [float, setFloat] = useState("0");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (!registerId && registers[0]) setRegisterId(registers[0].id); }, [registers, registerId]);
  useEffect(() => { if (!warehouseId && warehouses[0]) setWarehouseId(warehouses[0].id); }, [warehouses, warehouseId]);

  async function open() {
    setErr(null);
    try {
      const s = await apiFetch<CashSession>("/api/v1/cash/sessions", {
        method: "POST",
        body: JSON.stringify({ register_id: registerId, warehouse_id: warehouseId || null, opening_float: Number(float) || 0 }),
      });
      onOpened(s);
    } catch (e: any) { setErr(e?.message ?? "Erreur"); }
  }

  return (
    <section className="max-w-xl rounded-xl border border-nx-line bg-nx-panel p-6">
      <h2 className="text-lg font-semibold">Ouvrir la caisse</h2>
      <p className="mt-1 text-sm text-nx-mute">Comptez le fonds de caisse avant la première vente. Il sera repris à la clôture.</p>
      {registers.length === 0 ? (
        <p className="mt-4 text-sm text-nx-amber">Toutes les caisses sont déjà ouvertes. Choisissez une session en haut à droite.</p>
      ) : (
        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <label className="text-sm">
            <span className="text-nx-mute">Caisse</span>
            <select value={registerId} onChange={(e) => setRegisterId(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2">
              {registers.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="text-nx-mute">Stock vendu depuis</span>
            <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2">
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </label>
          <label className="text-sm sm:col-span-2">
            <span className="text-nx-mute">Fonds de caisse (HTG)</span>
            <input inputMode="decimal" value={float} onChange={(e) => setFloat(e.target.value)}
                   className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" />
          </label>
          {err && <p className="text-sm text-nx-hot sm:col-span-2">{err}</p>}
          <button onClick={open} disabled={!registerId || !warehouseId}
                  className="rounded-lg bg-nx-cyan px-4 py-2.5 font-semibold text-nx-bg hover:shadow-glow disabled:opacity-40 sm:col-span-2">
            Ouvrir la caisse
          </button>
        </div>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- vente */

function Till({ session, rate, onChanged, onClosed }: {
  session: CashSession; rate: number; onChanged: () => Promise<unknown>; onClosed: () => void;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<CatalogItem[]>([]);
  const [cart, setCart] = useState<CartLine[]>([]);
  const [method, setMethod] = useState<Method>("cash");
  const [tendered, setTendered] = useState("");
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "err" | "warn"; text: string } | null>(null);
  const [receipt, setReceipt] = useState<{ number: string; total: number; change: number; method: Method } | null>(null);
  const [modal, setModal] = useState<"movement" | "close" | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  // Recherche différée (nom, code, DCI) ; un code-barres exact + Entrée ajoute directement
  useEffect(() => {
    const term = q.trim();
    if (!term) { setResults([]); return; }
    const t = setTimeout(async () => {
      try {
        const p = new URLSearchParams({ q: term });
        if (session.warehouse_id) p.set("warehouse_id", session.warehouse_id);
        setResults(await apiFetch<CatalogItem[]>(`/api/v1/pos/catalog?${p}`));
      } catch { setResults([]); }
    }, 220);
    return () => clearTimeout(t);
  }, [q, session.warehouse_id]);

  function add(item: CatalogItem) {
    if (needsRx(item)) {
      setMsg({ tone: "warn", text: `${item.name} est ${item.is_controlled ? "un médicament réglementé" : "sur ordonnance"} : délivrez-le depuis Ordonnances, après validation du pharmacien.` });
      return;
    }
    if (item.unit_price <= 0) {
      setMsg({ tone: "warn", text: `${item.name} n'a pas de prix public : ajoutez-le dans Caisse & finance → Prix & promotions.` });
      return;
    }
    setCart((c) => {
      const i = c.findIndex((l) => l.item_id === item.item_id);
      const current = i >= 0 ? c[i].quantity : 0;
      if (current + 1 > item.available) {
        setMsg({ tone: "warn", text: `Stock insuffisant pour ${item.name} (${item.available} disponible${item.available > 1 ? "s" : ""}).` });
        return c;
      }
      setMsg(null);
      if (i >= 0) return c.map((l, k) => (k === i ? { ...l, quantity: l.quantity + 1 } : l));
      return [...c, { ...item, quantity: 1 }];
    });
    setQ(""); setResults([]); setReceipt(null);
    searchRef.current?.focus();
  }

  function setQty(id: string, qty: number) {
    setCart((c) => c.flatMap((l) => {
      if (l.item_id !== id) return [l];
      if (qty <= 0) return [];
      return [{ ...l, quantity: Math.min(qty, l.available) }];
    }));
  }

  const totals = useMemo(() => cart.reduce((acc, l) => {
    const a = lineAmounts(l);
    return { base: acc.base + a.base, tax: acc.tax + a.tax, promo: acc.promo + a.promo, total: acc.total + a.total };
  }, { base: 0, tax: 0, promo: 0, total: 0 }), [cart]);
  const total = Math.round(totals.total * 100) / 100;
  const tenderedN = Number(tendered.replace(",", ".")) || 0;
  const change = method === "cash" ? Math.max(0, tenderedN - total) : 0;
  const canPay = cart.length > 0 && !busy && (method !== "cash" || tendered === "" || tenderedN >= total)
    && (method !== "mobile" || reference.trim().length >= 3);

  async function pay() {
    setBusy(true); setMsg(null);
    try {
      const sale = await apiFetch<{ sale_number: string; total: number }>("/api/v1/pos/sales", {
        method: "POST",
        body: JSON.stringify({
          warehouse_id: session.warehouse_id, cash_session_id: session.id,
          lines: cart.map((l) => ({ item_type: l.item_type, item_id: l.item_id, quantity: l.quantity })),
          payments: [{ method, amount: total, reference: reference.trim() || null }],
        }),
      });
      setReceipt({ number: sale.sale_number, total: sale.total, change, method });
      setCart([]); setTendered(""); setReference(""); setMethod("cash");
      await onChanged();
    } catch (e: any) {
      setMsg({ tone: "err", text: e?.message ?? "Erreur" });
    } finally {
      setBusy(false);
      searchRef.current?.focus();
    }
  }

  const s = session.summary;
  return (
    <>
      {/* Bandeau de session */}
      <section className="grid gap-3 rounded-xl border border-nx-line bg-nx-panel p-4 sm:grid-cols-2 xl:grid-cols-5">
        <Stat label="Caisse" value={session.register_name ?? "—"}
              sub={`ouverte par ${session.opened_by_name ?? "—"} à ${new Date(session.opened_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}`} />
        <Stat label="Ventes" value={htg(s?.sales_total ?? 0)} sub={`${s?.sales_count ?? 0} ticket(s)${s?.voided_count ? ` · ${s.voided_count} annulé(s)` : ""}`} />
        <Stat label="Fonds de caisse" value={htg(session.opening_float)} />
        <Stat label="Espèces attendues" value={htg(s?.expected_cash ?? 0)} accent
              sub={s && (s.cash_in || s.cash_out) ? `entrées ${htg(s.cash_in)} · sorties ${htg(s.cash_out)}` : undefined} />
        <div className="flex items-center justify-end gap-2">
          <button onClick={() => setModal("movement")} className="rounded-lg border border-nx-line px-3 py-2 text-sm hover:border-nx-cyan hover:text-nx-cyan">
            Entrée / sortie
          </button>
          <button onClick={() => setModal("close")} className="rounded-lg border border-nx-hot/60 px-3 py-2 text-sm text-nx-hot hover:bg-nx-hot/10">
            Clôturer
          </button>
        </div>
      </section>

      <div className="grid gap-5 xl:grid-cols-[1fr_380px]">
        {/* Recherche + panier */}
        <section className="space-y-4">
          <div className="relative">
            <input
              ref={searchRef} autoFocus value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && results.length) add(results.find((r) => r.exact_barcode) ?? results[0]);
                if (e.key === "Escape") { setQ(""); setResults([]); }
              }}
              placeholder="Scanner un code-barres ou chercher un article (nom, code, DCI)…"
              aria-label="Rechercher un article"
              className="w-full rounded-xl border border-nx-line px-4 py-3.5 text-base"
            />
            {results.length > 0 && (
              <ul className="absolute z-20 mt-1 max-h-80 w-full overflow-y-auto rounded-xl border border-nx-line bg-nx-panel2 shadow-glow">
                {results.map((r) => (
                  <li key={r.item_id}>
                    <button onClick={() => add(r)} className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-nx-panel">
                      <span>
                        <span className="font-medium">{r.name}</span>{r.strength ? <span className="text-nx-mute"> · {r.strength}</span> : null}
                        <span className="block text-xs text-nx-mute">
                          {r.code} · {r.available} en stock
                          {r.promotion && <span className="text-nx-ok"> · promo {r.promotion.type === "percent" ? `-${r.promotion.value} %` : `-${htg(r.promotion.value)}`}</span>}
                        </span>
                      </span>
                      <span className="text-right">
                        <span className="tabular-nums">{htg(r.unit_price)}</span>
                        {needsRx(r) && <span className="block text-[11px] text-nx-amber">{r.is_controlled ? "Réglementé" : "Sur ordonnance"}</span>}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {msg && (
            <p className={`rounded-lg border px-4 py-2 text-sm ${
              msg.tone === "err" ? "border-nx-hot/50 bg-nx-hot/10 text-nx-hot"
                : msg.tone === "warn" ? "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" : "border-nx-ok/50 text-nx-ok"}`}>
              {msg.text}{msg.tone === "warn" && msg.text.includes("Ordonnances") && <> <Link href="/prescriptions" className="underline">Ouvrir Ordonnances</Link></>}
            </p>
          )}

          <div className="overflow-hidden rounded-xl border border-nx-line bg-nx-panel">
            <table className="w-full text-sm">
              <thead className="border-b border-nx-line text-left text-[10px] uppercase tracking-[0.16em] text-nx-mute">
                <tr>
                  <th className="px-4 py-3 font-medium">Article</th>
                  <th className="px-4 py-3 font-medium">Quantité</th>
                  <th className="px-4 py-3 text-right font-medium">Prix</th>
                  <th className="px-4 py-3 text-right font-medium">Total</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-line/60">
                {cart.length === 0 && (
                  <tr><td colSpan={5} className="px-4 py-10 text-center text-nx-mute">
                    {receipt ? "Vente enregistrée. Scannez l'article suivant." : "Panier vide : scannez ou recherchez un article."}
                  </td></tr>
                )}
                {cart.map((l) => {
                  const a = lineAmounts(l);
                  return (
                    <tr key={l.item_id}>
                      <td className="px-4 py-3">
                        {l.name}
                        {l.promotion && <span className="block text-xs text-nx-ok">{l.promotion.name} · −{htg(a.promo)}</span>}
                        {l.tax_rate > 0 && <span className="block text-xs text-nx-mute">TCA {l.tax_rate} %</span>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="inline-flex items-center rounded-lg border border-nx-line">
                          <button onClick={() => setQty(l.item_id, l.quantity - 1)} className="px-3 py-1.5 hover:text-nx-cyan" aria-label="Moins">−</button>
                          <input value={l.quantity} onChange={(e) => setQty(l.item_id, Number(e.target.value) || 0)}
                                 className="w-12 border-0 bg-transparent text-center tabular-nums" aria-label={`Quantité ${l.name}`} />
                          <button onClick={() => setQty(l.item_id, l.quantity + 1)} disabled={l.quantity >= l.available}
                                  className="px-3 py-1.5 hover:text-nx-cyan disabled:opacity-30" aria-label="Plus">+</button>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{htg(l.unit_price)}</td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">{htg(a.total)}</td>
                      <td className="px-2 py-3 text-right">
                        <button onClick={() => setQty(l.item_id, 0)} className="text-nx-mute hover:text-nx-hot" aria-label={`Retirer ${l.name}`}>✕</button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        {/* Encaissement */}
        <aside className="space-y-4">
          <section className="rounded-xl border border-nx-line bg-gradient-to-b from-nx-panel2 to-nx-panel p-5">
            <dl className="space-y-1.5 text-sm">
              <Row k="Sous-total" v={htg(totals.base)} />
              {totals.tax > 0 && <Row k="TCA" v={htg(totals.tax)} />}
              {totals.promo > 0 && <Row k="Promotions" v={`−${htg(totals.promo)}`} tone="ok" />}
            </dl>
            <div className="mt-3 border-t border-nx-line pt-3">
              <div className="text-xs uppercase tracking-[0.16em] text-nx-mute">Total à payer</div>
              <div className="text-4xl font-semibold tabular-nums text-nx-cyan">{htg(total)}</div>
              <div className="text-sm text-nx-mute">≈ {usd(total / rate)} au taux de {rate} HTG</div>
            </div>

            <div className="mt-5 grid grid-cols-3 gap-2" role="radiogroup" aria-label="Mode de paiement">
              {(["cash", "mobile", "card"] as Method[]).map((m) => (
                <button key={m} role="radio" aria-checked={method === m} onClick={() => setMethod(m)}
                        className={`rounded-lg border px-2 py-2 text-xs font-medium ${method === m ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line text-nx-ink hover:border-nx-cyan/60"}`}>
                  {METHOD_LABEL[m]}
                </button>
              ))}
            </div>

            {method === "cash" && (
              <div className="mt-4 space-y-2">
                <label className="block text-sm">
                  <span className="text-nx-mute">Montant reçu (HTG)</span>
                  <input inputMode="decimal" value={tendered} onChange={(e) => setTendered(e.target.value)}
                         placeholder={total ? String(total) : "0"} className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" />
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {[250, 500, 1000, 2000].map((v) => (
                    <button key={v} onClick={() => setTendered(String(v))} className="rounded border border-nx-line px-2 py-1 text-xs hover:border-nx-cyan">{v}</button>
                  ))}
                </div>
                {tendered !== "" && tenderedN < total && <p className="text-sm text-nx-hot">Montant insuffisant.</p>}
                {change > 0 && <p className="text-sm">Monnaie à rendre : <strong className="text-nx-ok tabular-nums">{htg(change)}</strong></p>}
              </div>
            )}
            {method === "mobile" && (
              <label className="mt-4 block text-sm">
                <span className="text-nx-mute">Référence de la transaction</span>
                <input value={reference} onChange={(e) => setReference(e.target.value)} placeholder="ex. MC-48291"
                       className="mt-1 w-full rounded-lg border px-3 py-2" />
              </label>
            )}
            {method === "card" && (
              <label className="mt-4 block text-sm">
                <span className="text-nx-mute">N° d&apos;autorisation (facultatif)</span>
                <input value={reference} onChange={(e) => setReference(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2" />
              </label>
            )}

            <button onClick={pay} disabled={!canPay}
                    className="mt-5 w-full rounded-xl bg-nx-cyan px-4 py-3.5 text-lg font-semibold text-nx-bg hover:shadow-glow disabled:opacity-40">
              {busy ? "Enregistrement…" : `Encaisser ${total ? htg(total) : ""}`}
            </button>
          </section>

          {receipt && (
            <section className="rounded-xl border border-nx-ok/40 bg-nx-ok/5 p-4 text-sm" aria-live="polite">
              <div className="font-semibold text-nx-ok">Vente enregistrée</div>
              <div className="mt-1 font-mono text-xs text-nx-mute">{receipt.number}</div>
              <div className="mt-2 flex justify-between"><span>Total</span><span className="tabular-nums">{htg(receipt.total)}</span></div>
              <div className="flex justify-between"><span>Paiement</span><span>{METHOD_LABEL[receipt.method]}</span></div>
              {receipt.change > 0 && <div className="flex justify-between"><span>Monnaie rendue</span><span className="tabular-nums">{htg(receipt.change)}</span></div>}
            </section>
          )}

          {s && s.payments.length > 0 && (
            <section className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm">
              <div className="mb-2 text-[10px] uppercase tracking-[0.16em] text-nx-mute">Encaissements de la session</div>
              {s.payments.map((p) => <Row key={p.method} k={METHOD_LABEL[p.method] ?? p.method} v={htg(p.amount)} />)}
            </section>
          )}
        </aside>
      </div>

      {modal === "movement" && <MovementModal session={session} onClose={() => setModal(null)} onDone={async () => { setModal(null); await onChanged(); }} />}
      {modal === "close" && <CloseModal session={session} onClose={() => setModal(null)} onDone={onClosed} />}
    </>
  );
}

function Stat({ label, value, sub, accent }: { label: string; value: string; sub?: string; accent?: boolean }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-[0.16em] text-nx-mute">{label}</div>
      <div className={`text-lg font-semibold tabular-nums ${accent ? "text-nx-cyan" : ""}`}>{value}</div>
      {sub && <div className="text-xs text-nx-mute">{sub}</div>}
    </div>
  );
}

function Row({ k, v, tone }: { k: string; v: string; tone?: "ok" }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-nx-mute">{k}</dt>
      <dd className={`tabular-nums ${tone === "ok" ? "text-nx-ok" : ""}`}>{v}</dd>
    </div>
  );
}

/* ---------------------------------------------------------------- fenêtres */

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}
           className="w-full max-w-md rounded-xl border border-nx-line bg-nx-panel p-6 text-nx-ink shadow-glow">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} className="text-nx-mute hover:text-nx-ink" aria-label="Fermer">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}

function MovementModal({ session, onClose, onDone }: { session: CashSession; onClose: () => void; onDone: () => void }) {
  const [direction, setDirection] = useState<"in" | "out">("out");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    setErr(null);
    try {
      await apiFetch(`/api/v1/cash/sessions/${session.id}/movements`, {
        method: "POST", body: JSON.stringify({ direction, amount: Number(amount), reason }),
      });
      onDone();
    } catch (e: any) { setErr(e?.message ?? "Erreur"); }
  }
  return (
    <Modal title="Entrée ou sortie d'espèces" onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div className="grid grid-cols-2 gap-2">
          {(["out", "in"] as const).map((d) => (
            <button key={d} onClick={() => setDirection(d)}
                    className={`rounded-lg border px-3 py-2 ${direction === d ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line"}`}>
              {d === "out" ? "Sortie (dépôt banque…)" : "Entrée (appoint…)"}
            </button>
          ))}
        </div>
        <label className="block"><span className="text-nx-mute">Montant (HTG)</span>
          <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        <label className="block"><span className="text-nx-mute">Motif</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="ex. Dépôt à la banque" className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        <p className="text-xs text-nx-mute">Une dépense (carburant, fournitures…) s&apos;enregistre plutôt dans Finance, en choisissant cette caisse : la sortie y est créée automatiquement.</p>
        {err && <p className="text-nx-hot">{err}</p>}
        <button onClick={save} disabled={!(Number(amount) > 0) || reason.trim().length < 2}
                className="w-full rounded-lg bg-nx-cyan px-4 py-2.5 font-semibold text-nx-bg disabled:opacity-40">Enregistrer</button>
      </div>
    </Modal>
  );
}

function CloseModal({ session, onClose, onDone }: { session: CashSession; onClose: () => void; onDone: () => void }) {
  const expected = session.summary?.expected_cash ?? 0;
  const [counted, setCounted] = useState("");
  const [notes, setNotes] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const diff = counted === "" ? null : Math.round((Number(counted.replace(",", ".")) - expected) * 100) / 100;
  async function close() {
    setErr(null);
    try {
      await apiFetch(`/api/v1/cash/sessions/${session.id}/close`, {
        method: "POST", body: JSON.stringify({ counted_cash: Number(counted.replace(",", ".")), notes: notes.trim() || null }),
      });
      onDone();
    } catch (e: any) { setErr(e?.message ?? "Erreur"); }
  }
  return (
    <Modal title="Clôturer la caisse" onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div className="flex justify-between rounded-lg border border-nx-line bg-nx-panel2 px-3 py-2">
          <span className="text-nx-mute">Espèces attendues</span><strong className="tabular-nums">{htg(expected)}</strong>
        </div>
        <label className="block"><span className="text-nx-mute">Espèces comptées (HTG)</span>
          <input autoFocus inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)}
                 className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" /></label>
        {diff !== null && (
          <p className={diff === 0 ? "text-nx-ok" : Math.abs(diff) <= 5 ? "text-nx-amber" : "text-nx-hot"}>
            {diff === 0 ? "Caisse juste." : `Écart : ${diff > 0 ? "+" : ""}${htg(diff)} ${diff > 0 ? "(excédent)" : "(manquant)"}`}
          </p>
        )}
        <label className="block"><span className="text-nx-mute">Justification {diff !== null && Math.abs(diff) > 5 ? "(obligatoire)" : "(facultatif)"}</span>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        {err && <p className="text-nx-hot">{err}</p>}
        <button onClick={close} disabled={counted === ""}
                className="w-full rounded-lg bg-nx-hot px-4 py-2.5 font-semibold text-white disabled:opacity-40">Clôturer la session</button>
      </div>
    </Modal>
  );
}
