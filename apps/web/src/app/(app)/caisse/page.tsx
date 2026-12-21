"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import AppShell from "@/components/AppShell";
import { apiFetch, isNetworkError } from "@/lib/api";
import {
  type OutboxSale, type Pack, type RejectedSale, decrementPack, dismissRejected, fetchPack, kvGet, kvSet,
  loadPack, newSyncId, offlineNumber, pendingSales, pingApi, queueSale, recentReceipts, registerServiceWorker,
  rejectedSales, saveReceipt, searchPack, syncOutbox,
} from "@/lib/offline";
import {
  type Receipt, type ReceiptSettings, DEFAULT_SETTINGS, loadSettings, paymentLabel, printReceipt, receiptHtml, saveSettings,
} from "@/lib/receipt";

/* Caisse : ouverture de session (fonds de caisse), vente au comptoir (recherche ou scan, panier,
   encaissement espèces / MonCash / NatCash / carte), tickets imprimés, mouvements d'espèces et
   clôture avec comptage. Continue de vendre pendant une coupure d'Internet ou de courant : les
   ventes attendent sur le poste et partent seules au retour de la connexion. Montants en HTG. */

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
type Provider = "moncash" | "natcash";
type ProviderInfo = { provider: Provider; label: string; mode: "demo" | "sandbox" | "live" };
type MobilePayment = {
  id: string; provider: Provider; provider_label: string; mode: string; order_id: string; amount: number;
  status: "pending" | "paid" | "failed" | "expired" | "cancelled"; payment_url: string | null;
  transaction_id: string | null; payer: string | null; message: string | null; expires_at: string | null; qr_svg?: string;
};
type Snapshot = { registers: Register[]; warehouses: Warehouse[]; sessions: CashSession[]; rate: number; saved_at: string };

const htg = (v: number) => `${new Intl.NumberFormat(locale(), { maximumFractionDigits: 2 }).format(v)} HTG`;
const usd = (v: number) => `$${new Intl.NumberFormat(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v)}`;
const METHOD_LABEL: Record<string, string> = {
  cash: tx("Espèces"), mobile: tx("MonCash / NatCash"), card: tx("Carte"), insurance: tx("Assurance"),
};
const PROVIDER_LABEL: Record<Provider, string> = { moncash: "MonCash", natcash: "NatCash" };
const ago = (iso: string) => {
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 1 ? tx("à l'instant") : m < 60 ? tx("il y a {0} min", m) : tx("il y a {0} h {1} min", Math.floor(m / 60), m % 60);
};
const SNAPSHOT_KEY = "caisse:snapshot";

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
  const [online, setOnline] = useState(true);
  const [snapshotAt, setSnapshotAt] = useState<string | null>(null);
  const [pending, setPending] = useState<OutboxSale[]>([]);
  const [rejected, setRejected] = useState<RejectedSale[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [syncNote, setSyncNote] = useState<{ tone: "ok" | "warn" | "err"; text: string; details?: string[] } | null>(null);
  const wasOnline = useRef(true);

  const refreshQueue = useCallback(async () => {
    const [p, r] = await Promise.all([pendingSales(), rejectedSales()]);
    setPending(p); setRejected(r);
    return p;
  }, []);

  const saveSnapshot = useCallback((patch: Partial<Snapshot>) => {
    kvGet<Snapshot>(SNAPSHOT_KEY).then((old) => {
      const snap = { registers: [], warehouses: [], sessions: [], rate: 131, ...old, ...patch, saved_at: new Date().toISOString() };
      kvSet(SNAPSHOT_KEY, snap);
    });
  }, []);

  const markOffline = useCallback(() => setOnline(false), []);

  const refreshSessions = useCallback(async () => {
    try {
      const s = await apiFetch<CashSession[]>("/api/v1/cash/sessions/current");
      setSessions(s); setOnline(true);
      saveSnapshot({ sessions: s });
      return s;
    } catch (e) {
      if (isNetworkError(e)) { setOnline(false); return null; }
      throw e;
    }
  }, [saveSnapshot]);

  useEffect(() => {
    registerServiceWorker();
    refreshQueue();
    (async () => {
      const saved = typeof window !== "undefined" ? localStorage.getItem("nx_cash_session") : null;
      try {
        const [regs, whs, s] = await Promise.all([
          apiFetch<Register[]>("/api/v1/cash/registers"),
          apiFetch<{ items: Warehouse[] }>("/api/v1/warehouses?size=100").then((r) => r.items).catch(() => []),
          apiFetch<CashSession[]>("/api/v1/cash/sessions/current"),
        ]);
        setRegisters(regs); setWarehouses(whs); setSessions(s);
        setSessionId(s.find((x) => x.id === saved)?.id ?? (s.length === 1 ? s[0].id : null));
        const r = await apiFetch<{ htg_per_usd: number }>("/api/v1/dashboard/exchange-rate").then((x) => x.htg_per_usd).catch(() => null);
        if (r) setRate(r);
        saveSnapshot({ registers: regs, warehouses: whs, sessions: s, ...(r ? { rate: r } : {}) });
      } catch (e) {
        if (!isNetworkError(e)) { setErr((e as Error)?.message ?? tx("Erreur")); return; }
        // Coupure : on rouvre la caisse avec la dernière copie connue
        setOnline(false);
        const snap = await kvGet<Snapshot>(SNAPSHOT_KEY);
        if (snap) {
          setRegisters(snap.registers); setWarehouses(snap.warehouses); setSessions(snap.sessions); setRate(snap.rate);
          setSnapshotAt(snap.saved_at);
          setSessionId(snap.sessions.find((x) => x.id === saved)?.id ?? (snap.sessions.length === 1 ? snap.sessions[0].id : null));
        }
      } finally {
        setLoaded(true);
      }
    })();
  }, [refreshQueue, saveSnapshot]);

  useEffect(() => {
    if (sessionId) localStorage.setItem("nx_cash_session", sessionId);
  }, [sessionId]);

  const sync = useCallback(async (manual = false) => {
    setSyncing(true);
    try {
      const rep = await syncOutbox();
      if (rep.offline) {
        setOnline(false);
        if (manual) setSyncNote({ tone: "warn", text: tx("Le serveur ne répond toujours pas. Les ventes restent sur ce poste.") });
      } else {
        const done = rep.created + rep.duplicates;
        if (done || rep.rejected) {
          setSyncNote({
            tone: rep.rejected ? "err" : rep.warnings.length ? "warn" : "ok",
            text: tx("{0} vente(s) hors ligne transmise(s){1}{2}.", done, rep.rejected ? `, ${rep.rejected} refusée(s)` : "", rep.warnings.length ? `, ${rep.warnings.length} point(s) à vérifier` : ""),
            details: rep.warnings.map((w) => `${w.sale_number} : ${w.text}`),
          });
        } else if (manual) {
          setSyncNote({ tone: "ok", text: tx("Tout est à jour.") });
        }
        await refreshSessions();
      }
    } catch (e) {
      setSyncNote({ tone: "err", text: (e as Error)?.message ?? tx("Synchronisation impossible") });
    } finally {
      await refreshQueue();
      setSyncing(false);
    }
  }, [refreshQueue, refreshSessions]);

  // Surveillance de la connexion : ping de l'API toutes les 20 s, synchro dès son retour
  useEffect(() => {
    let stop = false;
    const check = async () => {
      const ok = await pingApi();
      if (!stop) setOnline(ok);
    };
    const t = window.setInterval(check, 20_000);
    const goOffline = () => setOnline(false);
    window.addEventListener("online", check);
    window.addEventListener("offline", goOffline);
    return () => { stop = true; window.clearInterval(t); window.removeEventListener("online", check); window.removeEventListener("offline", goOffline); };
  }, []);

  useEffect(() => {
    if (online && !wasOnline.current) sync();
    if (online && wasOnline.current && pending.length && !syncing) sync();
    wasOnline.current = online;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [online]);

  const session = sessions.find((s) => s.id === sessionId) ?? null;
  const sessionPending = pending.filter((p) => p.cash_session_id === sessionId);

  return (
    <AppShell>
      <div className="min-h-screen space-y-5 bg-nx-bg p-6 text-nx-ink lg:p-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-nx-cyan">{tx("Caisse & Finance")}</div>
            <h1 className="text-3xl font-semibold tracking-tight">{tx("Caisse")}</h1>
          </div>
          {sessions.length > 0 && (
            <div className="flex items-center gap-2 text-sm">
              <span className="text-nx-mute">{tx("Session :")}</span>
              <select value={sessionId ?? ""} onChange={(e) => setSessionId(e.target.value || null)}
                      className="rounded-lg border border-nx-line px-3 py-2" aria-label={tx("Session de caisse")}>
                <option value="">{tx("Ouvrir une autre caisse…")}</option>
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>{s.register_name} · {s.opened_by_name}</option>
                ))}
              </select>
            </div>
          )}
        </header>

        <ConnectionBar online={online} pending={pending} rejected={rejected} syncing={syncing} note={syncNote}
                       snapshotAt={!online ? snapshotAt : null}
                       onSync={() => sync(true)} onDismissNote={() => setSyncNote(null)}
                       onDismissRejected={async (id) => { await dismissRejected(id); refreshQueue(); }} />

        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-4 py-2 text-sm text-nx-hot">{err}</p>}

        {loaded && !session && (online ? (
          <OpenSession
            registers={registers.filter((r) => !sessions.some((s) => s.register_id === r.id))}
            warehouses={warehouses}
            onOpened={async (s) => { await refreshSessions(); setSessionId(s.id); }}
          />
        ) : (
          <section className="max-w-xl rounded-xl border border-nx-amber/40 bg-nx-amber/5 p-6 text-sm">
            <h2 className="text-lg font-semibold text-nx-amber">{tx("Pas de session de caisse sur ce poste")}</h2>
            <p className="mt-2 text-nx-mute">
              {tx("L'ouverture d'une caisse se fait avec le serveur. Pendant une coupure, seules les sessions déjà ouvertes sur ce poste peuvent continuer à vendre. Ouvrez la caisse chaque matin tant que la connexion tient.")}
            </p>
          </section>
        ))}

        {session && (
          <Till session={session} rate={rate} online={online} onOffline={markOffline}
                pending={sessionPending}
                onChanged={async () => { await refreshQueue(); await refreshSessions(); }}
                onClosed={async () => { localStorage.removeItem("nx_cash_session"); setSessionId(null); await refreshSessions(); }} />
        )}
      </div>
    </AppShell>
  );
}

/* ---------------------------------------------------------------- connexion */

function ConnectionBar({ online, pending, rejected, syncing, note, snapshotAt, onSync, onDismissNote, onDismissRejected }: {
  online: boolean; pending: OutboxSale[]; rejected: RejectedSale[]; syncing: boolean;
  note: { tone: "ok" | "warn" | "err"; text: string; details?: string[] } | null; snapshotAt: string | null;
  onSync: () => void; onDismissNote: () => void; onDismissRejected: (id: string) => void;
}) {
  const total = pending.reduce((a, p) => a + p.total, 0);
  return (
    <div className="space-y-2">
      <div role="status" aria-live="polite"
           className={`flex flex-wrap items-center gap-3 rounded-xl border px-4 py-2.5 text-sm ${
             online ? "border-nx-line bg-nx-panel" : "border-nx-amber/50 bg-nx-amber/10"}`}>
        <span className={`inline-block h-2.5 w-2.5 rounded-full ${online ? "bg-nx-ok" : "animate-pulseDot bg-nx-amber"}`} aria-hidden />
        <span className={online ? "text-nx-ink" : "font-semibold text-nx-amber"}>
          {online ? tx("En ligne") : tx("Hors ligne : la caisse continue de vendre")}
        </span>
        {!online && snapshotAt && <span className="text-xs text-nx-mute">{tx("données de caisse du poste (")}{ago(snapshotAt)})</span>}
        {pending.length > 0 && (
          <span className="rounded-full border border-nx-amber/50 px-2.5 py-0.5 text-xs text-nx-amber">
            {pending.length} {tx("vente(s) en attente ·")} {htg(total)}
          </span>
        )}
        {rejected.length > 0 && (
          <span className="rounded-full border border-nx-hot/50 px-2.5 py-0.5 text-xs text-nx-hot">{rejected.length} {tx("refusée(s) au retour")}</span>
        )}
        <span className="flex-1" />
        {(pending.length > 0 || !online) && (
          <button onClick={onSync} disabled={syncing}
                  className="rounded-lg border border-nx-line px-3 py-1.5 text-xs hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-50">
            {syncing ? tx("Synchronisation…") : online ? tx("Synchroniser maintenant") : tx("Réessayer la connexion")}
          </button>
        )}
      </div>
      {note && (
        <div className={`rounded-lg border px-4 py-2 text-sm ${
          note.tone === "err" ? "border-nx-hot/50 bg-nx-hot/10 text-nx-hot" : note.tone === "warn" ? "border-nx-amber/50 bg-nx-amber/10 text-nx-amber" : "border-nx-ok/40 text-nx-ok"}`}>
          <div className="flex justify-between gap-3">
            <span>{note.text}</span>
            <button onClick={onDismissNote} aria-label={tx("Masquer")} className="text-nx-mute hover:text-nx-ink">✕</button>
          </div>
          {note.details && note.details.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-xs text-nx-ink/80">{note.details.slice(0, 8).map((d) => <li key={d}>{d}</li>)}</ul>
          )}
        </div>
      )}
      {rejected.length > 0 && (
        <div className="rounded-lg border border-nx-hot/40 bg-nx-hot/5 px-4 py-3 text-sm">
          <div className="font-medium text-nx-hot">{tx("Ventes hors ligne refusées par le serveur : à reprendre avec le responsable")}</div>
          <ul className="mt-2 space-y-1">
            {rejected.map((r) => (
              <li key={r.sync_id} className="flex flex-wrap items-center justify-between gap-2">
                <span><span className="font-mono text-xs">{r.sale_number}</span> · {htg(r.total)} · {r.error}</span>
                <button onClick={() => onDismissRejected(r.sync_id)} className="text-xs text-nx-mute underline hover:text-nx-ink">{tx("Marquer comme traité")}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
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
    } catch (e: any) { setErr(isNetworkError(e) ? tx("Pas de connexion au serveur : l'ouverture de la caisse attend son retour.") : e?.message ?? tx("Erreur")); }
  }

  return (
    <section className="max-w-xl rounded-xl border border-nx-line bg-nx-panel p-6">
      <h2 className="text-lg font-semibold">{tx("Ouvrir la caisse")}</h2>
      <p className="mt-1 text-sm text-nx-mute">{tx("Comptez le fonds de caisse avant la première vente. Il sera repris à la clôture.")}</p>
      {registers.length === 0 ? (
        <p className="mt-4 text-sm text-nx-amber">{tx("Toutes les caisses sont déjà ouvertes. Choisissez une session en haut à droite.")}</p>
      ) : (
        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <label className="text-sm">
            <span className="text-nx-mute">{tx("Caisse")}</span>
            <select value={registerId} onChange={(e) => setRegisterId(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2">
              {registers.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </label>
          <label className="text-sm">
            <span className="text-nx-mute">{tx("Stock vendu depuis")}</span>
            <select value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2">
              {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </label>
          <label className="text-sm sm:col-span-2">
            <span className="text-nx-mute">{tx("Fonds de caisse (HTG)")}</span>
            <input inputMode="decimal" value={float} onChange={(e) => setFloat(e.target.value)}
                   className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" />
          </label>
          {err && <p className="text-sm text-nx-hot sm:col-span-2">{err}</p>}
          <button onClick={open} disabled={!registerId || !warehouseId}
                  className="rounded-lg bg-nx-cyan px-4 py-2.5 font-semibold text-nx-bg hover:shadow-glow disabled:opacity-40 sm:col-span-2">
            {tx("Ouvrir la caisse")}
          </button>
        </div>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- vente */

function Till({ session, rate, online, onOffline, pending, onChanged, onClosed }: {
  session: CashSession; rate: number; online: boolean; onOffline: () => void; pending: OutboxSale[];
  onChanged: () => Promise<unknown>; onClosed: () => void;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<CatalogItem[]>([]);
  const [cart, setCart] = useState<CartLine[]>([]);
  const [method, setMethod] = useState<Method>("cash");
  const [provider, setProvider] = useState<Provider>("moncash");
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [manualRef, setManualRef] = useState(false);
  const [phone, setPhone] = useState("");
  const [tendered, setTendered] = useState("");
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "err" | "warn"; text: string } | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [modal, setModal] = useState<"movement" | "close" | "settings" | "journal" | "mobile" | null>(null);
  const [pack, setPack] = useState<Pack | null>(null);
  const [settings, setSettings] = useState<ReceiptSettings>(DEFAULT_SETTINGS);
  const searchRef = useRef<HTMLInputElement>(null);
  const wh = session.warehouse_id;

  useEffect(() => { setSettings(loadSettings()); }, []);
  useEffect(() => {
    apiFetch<ProviderInfo[]>("/api/v1/payments/mobile/providers").then(setProviders).catch(() => {});
  }, []);

  // Catalogue hors ligne : copie locale tout de suite, puis rechargée à l'ouverture et toutes les 15 min
  useEffect(() => {
    if (!wh) return;
    let stop = false;
    loadPack(wh).then((p) => { if (!stop && p) setPack(p); });
    const refresh = () => fetchPack(wh).then((p) => { if (!stop) setPack(p); }).catch((e) => { if (isNetworkError(e)) onOffline(); });
    if (online) refresh();
    const t = window.setInterval(() => { if (online) refresh(); }, 15 * 60_000);
    return () => { stop = true; window.clearInterval(t); };
  }, [wh, online, onOffline]);

  // Recherche différée (nom, code, DCI) ; un code-barres exact + Entrée ajoute directement
  useEffect(() => {
    const term = q.trim();
    if (!term) { setResults([]); return; }
    const local = () => setResults(pack ? searchPack(pack, term) : []);
    if (!online) { local(); return; }
    const t = setTimeout(async () => {
      try {
        const p = new URLSearchParams({ q: term });
        if (wh) p.set("warehouse_id", wh);
        setResults(await apiFetch<CatalogItem[]>(`/api/v1/pos/catalog?${p}`));
      } catch (e) {
        if (isNetworkError(e)) { onOffline(); local(); } else setResults([]);
      }
    }, 220);
    return () => clearTimeout(t);
  }, [q, wh, online, pack, onOffline]);

  useEffect(() => { if (!online && method === "mobile") setManualRef(true); }, [online, method]);
  useEffect(() => { if (online) setMsg((m) => (m?.text.includes(tx("sur ce poste")) ? null : m)); }, [online]);

  function add(item: CatalogItem) {
    if (needsRx(item)) {
      setMsg({ tone: "warn", text: tx("{0} est {1} : délivrez-le depuis Ordonnances, après validation du pharmacien.", item.name, item.is_controlled ? "un médicament réglementé" : "sur ordonnance") });
      return;
    }
    if (item.unit_price <= 0) {
      setMsg({ tone: "warn", text: tx("{0} n'a pas de prix public : ajoutez-le dans Caisse & finance → Prix & promotions.", item.name) });
      return;
    }
    setCart((c) => {
      const i = c.findIndex((l) => l.item_id === item.item_id);
      const current = i >= 0 ? c[i].quantity : 0;
      if (current + 1 > item.available) {
        setMsg({ tone: "warn", text: tx("Stock insuffisant pour {0} ({1} disponible{2}).", item.name, item.available, item.available > 1 ? "s" : "") });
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
  const providerInfo = providers.find((p) => p.provider === provider);
  const useQr = method === "mobile" && online && !manualRef;
  const canPay = cart.length > 0 && !busy && (method !== "cash" || tendered === "" || tenderedN >= total)
    && (method !== "mobile" || useQr || reference.trim().length >= 3);

  function buildReceipt(number: string, soldAt: string, offline: boolean, payments: Receipt["payments"]): Receipt {
    return {
      number, sold_at: soldAt, offline,
      pharmacy: pack?.pharmacy_name ?? "", warehouse: pack?.warehouse.name ?? "", address: pack?.warehouse.address ?? null,
      cashier: pack?.cashier_name ?? session.opened_by_name ?? "", register: session.register_name,
      lines: cart.map((l) => {
        const a = lineAmounts(l);
        return { name: l.strength ? `${l.name} ${l.strength}` : l.name, quantity: l.quantity, unit_price: l.unit_price,
                 tax_rate: l.tax_rate, promo: Math.round(a.promo * 100) / 100, total: Math.round(a.total * 100) / 100 };
      }),
      subtotal: Math.round(totals.base * 100) / 100, tax: Math.round(totals.tax * 100) / 100,
      promo: Math.round(totals.promo * 100) / 100, total, rate: pack?.htg_per_usd ?? rate,
      payments, tendered: method === "cash" && tendered !== "" ? tenderedN : null, change,
    };
  }

  async function finish(r: Receipt) {
    setReceipt(r);
    await saveReceipt(r);
    if (wh) { const p = await decrementPack(wh, cart.map((l) => ({ item_id: l.item_id, quantity: l.quantity }))); if (p) setPack({ ...p }); }
    if (settings.autoPrint) printReceipt(r, settings);
    setCart([]); setTendered(""); setReference(""); setPhone(""); setMethod("cash");
    if (!online) setManualRef(false);
    await onChanged();
  }

  /** Enregistre la vente : en ligne si possible, sinon dans la file du poste (même identifiant : jamais de doublon). */
  async function record(payment: { method: Method; reference: string | null; provider: Provider | null; mobile_payment_id?: string | null }) {
    setBusy(true); setMsg(null);
    const syncId = newSyncId();
    const soldAt = new Date().toISOString();
    const payRow = { method: payment.method, amount: total, reference: payment.reference, provider: payment.provider };
    const queueOffline = async (note?: string) => {
      const number = offlineNumber(pack?.warehouse.code ?? "");
      const sale: OutboxSale = {
        sync_id: syncId, sale_number: number, sold_at: soldAt, warehouse_id: wh!, cash_session_id: session.id,
        lines: cart.map((l) => ({ item_type: l.item_type, item_id: l.item_id, quantity: l.quantity, unit_price: l.unit_price,
                                  tax_rate: l.tax_rate, discount: Math.round(lineAmounts(l).promo * 100) / 100 })),
        payments: [payRow], discount: 0, total,
      };
      await queueSale(sale);
      await finish(buildReceipt(number, soldAt, true, [{ ...payRow, verify: payment.method === "mobile" && !payment.mobile_payment_id }]));
      setMsg({ tone: "warn", text: note ?? tx("Vente gardée sur ce poste : elle partira au serveur dès le retour de la connexion.") });
    };
    try {
      if (!online) { await queueOffline(); return; }
      try {
        const sale = await apiFetch<{ sale_number: string; total: number; sold_at: string }>("/api/v1/pos/sales", {
          method: "POST",
          body: JSON.stringify({
            warehouse_id: wh, cash_session_id: session.id, sync_id: syncId,
            lines: cart.map((l) => ({ item_type: l.item_type, item_id: l.item_id, quantity: l.quantity })),
            payments: [{ ...payRow, mobile_payment_id: payment.mobile_payment_id ?? null }],
          }),
        });
        await finish(buildReceipt(sale.sale_number, sale.sold_at ?? soldAt, false, [payRow]));
      } catch (e) {
        if (!isNetworkError(e)) throw e;
        onOffline();
        await queueOffline(tx("Connexion perdue pendant l'encaissement : vente gardée sur ce poste, transmise au retour (sans doublon)."));
      }
    } catch (e: any) {
      setMsg({ tone: "err", text: e?.message ?? tx("Erreur") });
    } finally {
      setBusy(false);
      searchRef.current?.focus();
    }
  }

  function pay() {
    if (!wh) { setMsg({ tone: "err", text: tx("Cette session n'a pas de dépôt de vente.") }); return; }
    if (useQr) { setModal("mobile"); return; }
    record({ method, reference: reference.trim() || null, provider: method === "mobile" ? provider : null });
  }

  // Résumé de session : chiffres du serveur + ventes encore sur le poste
  const s = session.summary;
  const pendingTotal = pending.reduce((a, p) => a + p.total, 0);
  const pendingCash = pending.reduce((a, p) => a + p.payments.filter((x) => x.method === "cash").reduce((b, x) => b + x.amount, 0), 0);
  const closeBlocked = !online ? tx("La clôture se fait en ligne : le comptage est comparé aux chiffres du serveur.")
    : pending.length ? tx("{0} vente(s) hors ligne attendent encore d'être transmises : synchronisez avant de clôturer.", pending.length) : null;

  return (
    <>
      {/* Bandeau de session */}
      <section className="grid gap-3 rounded-xl border border-nx-line bg-nx-panel p-4 sm:grid-cols-2 xl:grid-cols-5">
        <Stat label={tx("Caisse")} value={session.register_name ?? "—"}
              sub={tx("ouverte par {0} à {1}", session.opened_by_name ?? "—", new Date(session.opened_at).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" }))} />
        <Stat label={tx("Ventes")} value={htg((s?.sales_total ?? 0) + pendingTotal)}
              sub={`${(s?.sales_count ?? 0) + pending.length} ticket(s)${pending.length ? tx(" dont {0} hors ligne", pending.length) : ""}${s?.voided_count ? tx(" · {0} annulé(s)", s.voided_count) : ""}`} />
        <Stat label={tx("Fonds de caisse")} value={htg(session.opening_float)} />
        <Stat label={tx("Espèces attendues")} value={htg((s?.expected_cash ?? 0) + pendingCash)} accent
              sub={s && (s.cash_in || s.cash_out) ? tx("entrées {0} · sorties {1}", htg(s.cash_in), htg(s.cash_out)) : undefined} />
        <div className="flex flex-wrap items-center justify-end gap-2">
          <button onClick={() => setModal("journal")} className="rounded-lg border border-nx-line px-3 py-2 text-sm hover:border-nx-cyan hover:text-nx-cyan">
            {tx("Tickets")}
          </button>
          <button onClick={() => setModal("settings")} className="rounded-lg border border-nx-line px-3 py-2 text-sm hover:border-nx-cyan hover:text-nx-cyan" aria-label={tx("Réglages des tickets")}>
            {tx("Imprimante")}
          </button>
          <button onClick={() => setModal("movement")} disabled={!online}
                  title={online ? undefined : tx("Disponible au retour de la connexion")}
                  className="rounded-lg border border-nx-line px-3 py-2 text-sm hover:border-nx-cyan hover:text-nx-cyan disabled:opacity-40">
            {tx("Entrée / sortie")}
          </button>
          <button onClick={() => setModal("close")} className="rounded-lg border border-nx-hot/60 px-3 py-2 text-sm text-nx-hot hover:bg-nx-hot/10">
            {tx("Clôturer")}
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
              placeholder={online ? tx("Scanner un code-barres ou chercher un article (nom, code, DCI)…") : tx("Hors ligne : recherche dans le catalogue du poste…")}
              aria-label={tx("Rechercher un article")}
              className="w-full rounded-xl border border-nx-line px-4 py-3.5 text-base"
            />
            {!online && (
              <p className="mt-1 text-xs text-nx-mute">
                {pack ? tx("Catalogue du poste : {0} articles, prix et stock du {1}.", pack.items.length, new Date(pack.generated_at).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }))
                  : tx("Aucun catalogue sur ce poste : ouvrez la caisse une fois en ligne pour pouvoir vendre pendant une coupure.")}
              </p>
            )}
            {results.length > 0 && (
              <ul className="absolute z-20 mt-1 max-h-80 w-full overflow-y-auto rounded-xl border border-nx-line bg-nx-panel2 shadow-glow">
                {results.map((r) => (
                  <li key={r.item_id}>
                    <button onClick={() => add(r)} className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-nx-panel">
                      <span>
                        <span className="font-medium">{r.name}</span>{r.strength ? <span className="text-nx-mute"> · {r.strength}</span> : null}
                        <span className="block text-xs text-nx-mute">
                          {r.code} · {r.available} {tx("en stock")}
                          {r.promotion && <span className="text-nx-ok"> {tx("· promo")} {r.promotion.type === "percent" ? `-${r.promotion.value} %` : `-${htg(r.promotion.value)}`}</span>}
                        </span>
                      </span>
                      <span className="text-right">
                        <span className="tabular-nums">{htg(r.unit_price)}</span>
                        {needsRx(r) && <span className="block text-[11px] text-nx-amber">{r.is_controlled ? tx("Réglementé") : tx("Sur ordonnance")}</span>}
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
              {msg.text}{msg.tone === "warn" && msg.text.includes(tx("Ordonnances")) && <> <Link href="/prescriptions" className="underline">{tx("Ouvrir Ordonnances")}</Link></>}
            </p>
          )}

          <div className="overflow-hidden rounded-xl border border-nx-line bg-nx-panel">
            <table className="w-full text-sm">
              <thead className="border-b border-nx-line text-left text-[10px] uppercase tracking-[0.16em] text-nx-mute">
                <tr>
                  <th className="px-4 py-3 font-medium">{tx("Article")}</th>
                  <th className="px-4 py-3 font-medium">{tx("Quantité")}</th>
                  <th className="px-4 py-3 text-right font-medium">{tx("Prix")}</th>
                  <th className="px-4 py-3 text-right font-medium">{tx("Total")}</th>
                  <th className="w-10" />
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-line/60">
                {cart.length === 0 && (
                  <tr><td colSpan={5} className="px-4 py-10 text-center text-nx-mute">
                    {receipt ? tx("Vente enregistrée. Scannez l'article suivant.") : tx("Panier vide : scannez ou recherchez un article.")}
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
                          <button onClick={() => setQty(l.item_id, l.quantity - 1)} className="px-3 py-1.5 hover:text-nx-cyan" aria-label={tx("Moins")}>−</button>
                          <input value={l.quantity} onChange={(e) => setQty(l.item_id, Number(e.target.value) || 0)}
                                 className="w-12 border-0 bg-transparent text-center tabular-nums" aria-label={tx("Quantité {0}", l.name)} />
                          <button onClick={() => setQty(l.item_id, l.quantity + 1)} disabled={l.quantity >= l.available}
                                  className="px-3 py-1.5 hover:text-nx-cyan disabled:opacity-30" aria-label={tx("Plus")}>+</button>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{htg(l.unit_price)}</td>
                      <td className="px-4 py-3 text-right font-medium tabular-nums">{htg(a.total)}</td>
                      <td className="px-2 py-3 text-right">
                        <button onClick={() => setQty(l.item_id, 0)} className="text-nx-mute hover:text-nx-hot" aria-label={tx("Retirer {0}", l.name)}>✕</button>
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
              <Row k={tx("Sous-total")} v={htg(totals.base)} />
              {totals.tax > 0 && <Row k="TCA" v={htg(totals.tax)} />}
              {totals.promo > 0 && <Row k={tx("Promotions")} v={`−${htg(totals.promo)}`} tone="ok" />}
            </dl>
            <div className="mt-3 border-t border-nx-line pt-3">
              <div className="text-xs uppercase tracking-[0.16em] text-nx-mute">{tx("Total à payer")}</div>
              <div className="text-4xl font-semibold tabular-nums text-nx-cyan">{htg(total)}</div>
              <div className="text-sm text-nx-mute">≈ {usd(total / rate)} {tx("au taux de")} {rate} HTG</div>
            </div>

            <div className="mt-5 grid grid-cols-3 gap-2" role="radiogroup" aria-label={tx("Mode de paiement")}>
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
                  <span className="text-nx-mute">{tx("Montant reçu (HTG)")}</span>
                  <input inputMode="decimal" value={tendered} onChange={(e) => setTendered(e.target.value)}
                         placeholder={total ? String(total) : "0"} className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" />
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {[250, 500, 1000, 2000].map((v) => (
                    <button key={v} onClick={() => setTendered(String(v))} className="rounded border border-nx-line px-2 py-1 text-xs hover:border-nx-cyan">{v}</button>
                  ))}
                </div>
                {tendered !== "" && tenderedN < total && <p className="text-sm text-nx-hot">{tx("Montant insuffisant.")}</p>}
                {change > 0 && <p className="text-sm">{tx("Monnaie à rendre :")} <strong className="text-nx-ok tabular-nums">{htg(change)}</strong></p>}
              </div>
            )}
            {method === "mobile" && (
              <div className="mt-4 space-y-3 text-sm">
                <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={tx("Opérateur")}>
                  {(["moncash", "natcash"] as Provider[]).map((p) => {
                    const info = providers.find((x) => x.provider === p);
                    return (
                      <button key={p} role="radio" aria-checked={provider === p} onClick={() => setProvider(p)}
                              className={`rounded-lg border px-2 py-2 text-left ${provider === p ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line hover:border-nx-cyan/60"}`}>
                        <span className="block font-medium">{PROVIDER_LABEL[p]}</span>
                        {info && <span className="block text-[10px] uppercase tracking-wider text-nx-mute">{info.mode === "demo" ? tx("démo") : info.mode === "sandbox" ? "test" : tx("réel")}</span>}
                      </button>
                    );
                  })}
                </div>
                {useQr ? (
                  <>
                    <p className="text-nx-mute">
                      {tx("Le client scanne le QR code avec son application")} {PROVIDER_LABEL[provider]} {tx("et valide. La vente s'enregistre seule dès que l'opérateur confirme le paiement.")}
                    </p>
                    {provider === "natcash" && (
                      <label className="block"><span className="text-nx-mute">{tx("Téléphone du client (facultatif)")}</span>
                        <input inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder={tx("ex. 3712 3456")}
                               className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
                    )}
                    <button onClick={() => setManualRef(true)} className="text-xs text-nx-mute underline hover:text-nx-ink">
                      {tx("Le client a déjà payé sur le numéro marchand ? Saisir la référence")}
                    </button>
                  </>
                ) : (
                  <>
                    <label className="block">
                      <span className="text-nx-mute">{tx("Référence de la transaction")} {PROVIDER_LABEL[provider]}</span>
                      <input value={reference} onChange={(e) => setReference(e.target.value)} placeholder={tx("ex. 2009384756")}
                             className="mt-1 w-full rounded-lg border px-3 py-2" />
                    </label>
                    <p className="text-xs text-nx-amber">
                      {online ? tx("Paiement non vérifié par l'opérateur : il sera à rapprocher du relevé.")
                        : tx("Hors ligne : vérifiez le SMS de confirmation sur le téléphone du client. Référence à rapprocher du relevé.")}
                    </p>
                    {online && <button onClick={() => setManualRef(false)} className="text-xs text-nx-mute underline hover:text-nx-ink">{tx("Revenir au paiement par QR code")}</button>}
                  </>
                )}
              </div>
            )}
            {method === "card" && (
              <label className="mt-4 block text-sm">
                <span className="text-nx-mute">{tx("N° d'autorisation (facultatif)")}</span>
                <input value={reference} onChange={(e) => setReference(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2" />
              </label>
            )}

            <button onClick={pay} disabled={!canPay}
                    className="mt-5 w-full rounded-xl bg-nx-cyan px-4 py-3.5 text-lg font-semibold text-nx-bg hover:shadow-glow disabled:opacity-40">
              {busy ? tx("Enregistrement…") : useQr ? tx("Demander {0} par {1}", total ? htg(total) : "", PROVIDER_LABEL[provider]) : tx("Encaisser {0}", total ? htg(total) : "")}
            </button>
            {!online && <p className="mt-2 text-center text-xs text-nx-amber">{tx("Hors ligne : la vente sera transmise au retour de la connexion.")}</p>}
          </section>

          {receipt && (
            <section className={`rounded-xl border p-4 text-sm ${receipt.offline ? "border-nx-amber/40 bg-nx-amber/5" : "border-nx-ok/40 bg-nx-ok/5"}`} aria-live="polite">
              <div className={`font-semibold ${receipt.offline ? "text-nx-amber" : "text-nx-ok"}`}>
                {receipt.offline ? tx("Vente enregistrée hors ligne") : tx("Vente enregistrée")}
              </div>
              <div className="mt-1 font-mono text-xs text-nx-mute">{receipt.number}</div>
              <div className="mt-2 flex justify-between"><span>{tx("Total")}</span><span className="tabular-nums">{htg(receipt.total)}</span></div>
              {receipt.payments.map((p, i) => (
                <div key={i} className="flex justify-between gap-2"><span>{tx("Paiement")}</span>
                  <span className="text-right">{paymentLabel(p)}{p.reference ? <span className="block text-xs text-nx-mute">{tx("réf.")} {p.reference}</span> : null}</span></div>
              ))}
              {receipt.change > 0 && <div className="flex justify-between"><span>{tx("Monnaie rendue")}</span><span className="tabular-nums">{htg(receipt.change)}</span></div>}
              <button onClick={() => printReceipt(receipt, settings)}
                      className="mt-3 w-full rounded-lg border border-nx-line px-3 py-2 font-medium hover:border-nx-cyan hover:text-nx-cyan">
                {tx("Imprimer le ticket")}
              </button>
            </section>
          )}

          {s && s.payments.length > 0 && (
            <section className="rounded-xl border border-nx-line bg-nx-panel p-4 text-sm">
              <div className="mb-2 text-[10px] uppercase tracking-[0.16em] text-nx-mute">{tx("Encaissements de la session")}</div>
              {s.payments.map((p) => <Row key={p.method} k={METHOD_LABEL[p.method] ?? p.method} v={htg(p.amount)} />)}
              {pendingTotal > 0 && <Row k={tx("Hors ligne (en attente)")} v={htg(pendingTotal)} />}
            </section>
          )}
        </aside>
      </div>

      {modal === "movement" && <MovementModal session={session} onClose={() => setModal(null)} onDone={async () => { setModal(null); await onChanged(); }} />}
      {modal === "close" && <CloseModal session={session} blocked={closeBlocked} onClose={() => setModal(null)} onDone={onClosed} />}
      {modal === "settings" && (
        <SettingsModal settings={settings} sample={receipt} onClose={() => setModal(null)}
                       onSave={(v) => { saveSettings(v); setSettings(v); setModal(null); }} />
      )}
      {modal === "journal" && <JournalModal settings={settings} onClose={() => setModal(null)} />}
      {modal === "mobile" && (
        <MobilePayModal provider={provider} amount={total} sessionId={session.id} phone={phone} label={providerInfo?.label ?? PROVIDER_LABEL[provider]}
                        onClose={() => setModal(null)}
                        onPaid={async (mp) => {
                          await record({ method: "mobile", provider: mp.provider, mobile_payment_id: mp.id,
                                         reference: mp.transaction_id ?? mp.order_id });
                          setModal(null);
                        }} />
      )}
    </>
  );
}

/* ---------------------------------------------------------------- MonCash / NatCash */

function MobilePayModal({ provider, amount, sessionId, phone, label, onClose, onPaid }: {
  provider: Provider; amount: number; sessionId: string; phone: string; label: string;
  onClose: () => void; onPaid: (mp: MobilePayment) => Promise<void>;
}) {
  const [mp, setMp] = useState<MobilePayment | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const [recording, setRecording] = useState(false);
  const done = useRef(false);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    apiFetch<MobilePayment>("/api/v1/payments/mobile", {
      method: "POST", body: JSON.stringify({ provider, amount, cash_session_id: sessionId, phone: phone.trim() || null }),
    }).then(setMp).catch((e) => setErr(isNetworkError(e) ? tx("Pas de connexion : prenez la référence à la main ou un autre moyen de paiement.") : e?.message ?? tx("Erreur")));
  }, [provider, amount, sessionId, phone]);

  const settle = useCallback(async (p: MobilePayment) => {
    if (done.current) return;
    done.current = true;
    setRecording(true);
    await onPaid(p);
  }, [onPaid]);

  // Suivi du paiement : toutes les 3 s tant que le client n'a pas validé
  useEffect(() => {
    if (!mp || mp.status !== "pending") return;
    const t = window.setInterval(async () => {
      try {
        const next = await apiFetch<MobilePayment>(`/api/v1/payments/mobile/${mp.id}`);
        setMp((old) => ({ ...next, qr_svg: next.qr_svg ?? old?.qr_svg }));
        if (next.status === "paid") settle(next);
      } catch { /* on réessaie au tour suivant */ }
    }, 3000);
    return () => window.clearInterval(t);
  }, [mp, settle]);

  useEffect(() => {
    if (!mp?.expires_at || mp.status !== "pending") { setLeft(null); return; }
    const tick = () => setLeft(Math.max(0, Math.round((new Date(mp.expires_at!).getTime() - Date.now()) / 1000)));
    tick();
    const t = window.setInterval(tick, 1000);
    return () => window.clearInterval(t);
  }, [mp?.expires_at, mp?.status]);

  async function simulate(outcome: "paid" | "failed") {
    if (!mp) return;
    try {
      const next = await apiFetch<MobilePayment>(`/api/v1/payments/mobile/${mp.id}/simulate`, { method: "POST", body: JSON.stringify({ outcome }) });
      setMp(next);
      if (next.status === "paid") settle(next);
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }

  async function cancel() {
    if (mp?.status === "pending") {
      await apiFetch(`/api/v1/payments/mobile/${mp.id}/cancel`, { method: "POST" }).catch(() => {});
    }
    onClose();
  }

  const status = mp?.status;
  return (
    <Modal title={tx("Paiement {0}", label)} onClose={cancel}>
      <div className="space-y-4 text-sm">
        <div className="flex items-baseline justify-between">
          <span className="text-nx-mute">{tx("Montant")}</span>
          <strong className="text-2xl tabular-nums text-nx-cyan">{htg(amount)}</strong>
        </div>
        {err && <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-3 py-2 text-nx-hot">{err}</p>}
        {!mp && !err && <p className="text-nx-mute">{tx("Création de la demande de paiement…")}</p>}
        {mp && status === "pending" && (
          <>
            {mp.qr_svg && (
              <div className="mx-auto w-56 rounded-xl p-2 [&>svg]:h-auto [&>svg]:w-full" aria-label={tx("QR code de paiement")}
                   style={{ background: "#ffffff" }} dangerouslySetInnerHTML={{ __html: mp.qr_svg }} />
            )}
            <p className="text-center text-nx-mute">
              {tx("Le client scanne ce code avec")} {label}{provider === "natcash" && phone ? tx(" ou valide la demande reçue sur son téléphone") : ""}.
              <br />{tx("Commande")} <span className="font-mono text-xs">{mp.order_id}</span>
              {left != null && <> {tx("· expire dans")} {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</>}
            </p>
            <p className="flex items-center justify-center gap-2 text-nx-cyan">
              <span className="inline-block h-2 w-2 animate-pulseDot rounded-full bg-nx-cyan" aria-hidden /> {tx("En attente de la confirmation de")} {label}…
            </p>
            {mp.mode === "demo" && (
              <div className="rounded-lg border border-dashed border-nx-line p-3">
                <div className="mb-2 text-xs text-nx-mute">{tx("Mode démo (aucun identifiant marchand) : simulez la réponse du client.")}</div>
                <div className="grid grid-cols-2 gap-2">
                  <button onClick={() => simulate("paid")} className="rounded-lg bg-nx-ok/90 px-3 py-2 font-semibold text-nx-bg">{tx("Le client paie")}</button>
                  <button onClick={() => simulate("failed")} className="rounded-lg border border-nx-hot/60 px-3 py-2 text-nx-hot">{tx("Le client refuse")}</button>
                </div>
              </div>
            )}
            {mp.mode !== "demo" && mp.payment_url && (
              <a href={mp.payment_url} target="_blank" rel="noreferrer" className="block text-center text-xs text-nx-mute underline">
                {tx("Ouvrir la page de paiement")} {label}
              </a>
            )}
          </>
        )}
        {status === "paid" && (
          <p className="rounded-lg border border-nx-ok/50 bg-nx-ok/10 px-3 py-2 text-nx-ok">
            {tx("Paiement confirmé")}{mp?.payer ? tx(" par {0}", mp.payer) : ""}{mp?.transaction_id ? tx(" · transaction {0}", mp.transaction_id) : ""}.
            {recording ? tx(" Enregistrement de la vente…") : ""}
          </p>
        )}
        {status && ["failed", "expired", "cancelled"].includes(status) && (
          <p className="rounded-lg border border-nx-hot/50 bg-nx-hot/10 px-3 py-2 text-nx-hot">{mp?.message ?? tx("Paiement non abouti.")} {tx("Rien n'a été encaissé.")}</p>
        )}
        <button onClick={cancel} disabled={recording}
                className="w-full rounded-lg border border-nx-line px-4 py-2 hover:border-nx-hot hover:text-nx-hot disabled:opacity-40">
          {status === "pending" ? tx("Annuler la demande") : tx("Fermer")}
        </button>
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- tickets */

const SAMPLE: Receipt = {
  number: "V-EXEMPLE", sold_at: new Date().toISOString(), offline: false, pharmacy: tx("Pharmacie"), warehouse: tx("Officine"),
  address: null, cashier: tx("Caissier"), register: tx("Caisse 1"),
  lines: [{ name: tx("Paracétamol 500 mg"), quantity: 2, unit_price: 75, tax_rate: 0, promo: 0, total: 150 },
          { name: tx("Gel hydroalcoolique 100 ml"), quantity: 1, unit_price: 250, tax_rate: 10, promo: 25, total: 250 }],
  subtotal: 400, tax: 25, promo: 25, total: 400, rate: 131,
  payments: [{ method: "mobile", provider: "moncash", amount: 400, reference: "2009384756" }], tendered: null, change: 0,
};

function SettingsModal({ settings, sample, onClose, onSave }: {
  settings: ReceiptSettings; sample: Receipt | null; onClose: () => void; onSave: (s: ReceiptSettings) => void;
}) {
  const [v, setV] = useState<ReceiptSettings>(settings);
  const preview = sample ?? SAMPLE;
  return (
    <Modal title={tx("Tickets et imprimante")} onClose={onClose} wide>
      <div className="grid gap-5 text-sm md:grid-cols-[1fr_300px]">
        <div className="space-y-3">
          <div>
            <span className="text-nx-mute">{tx("Format du papier")}</span>
            <div className="mt-1 grid grid-cols-3 gap-2">
              {([["58", tx("Thermique 58 mm")], ["80", tx("Thermique 80 mm")], ["a4", tx("Feuille A4")]] as const).map(([k, l]) => (
                <button key={k} onClick={() => setV({ ...v, paper: k })} aria-pressed={v.paper === k}
                        className={`rounded-lg border px-2 py-2 text-xs ${v.paper === k ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line"}`}>{l}</button>
              ))}
            </div>
          </div>
          <label className="block"><span className="text-nx-mute">{tx("Lignes d'en-tête (téléphone, NIF, horaires…)")}</span>
            <textarea rows={3} value={v.header} onChange={(e) => setV({ ...v, header: e.target.value })}
                      placeholder={tx("Tél. 509 2222 0000\nNIF 000-000-000-0")} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
          <label className="block"><span className="text-nx-mute">{tx("Message de bas de ticket")}</span>
            <textarea rows={3} value={v.footer} onChange={(e) => setV({ ...v, footer: e.target.value })} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={v.autoPrint} onChange={(e) => setV({ ...v, autoPrint: e.target.checked })} />
            {tx("Imprimer automatiquement après chaque vente")}</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={v.showUsd} onChange={(e) => setV({ ...v, showUsd: e.target.checked })} />
            {tx("Afficher l'équivalent en dollars")}</label>
          <p className="text-xs text-nx-mute">
            {tx("Dans la fenêtre d'impression, choisissez l'imprimante du comptoir, marges « aucune » et décochez en-têtes et pieds de page du navigateur. Ces réglages restent sur ce poste.")}
          </p>
          <div className="flex gap-2">
            <button onClick={() => printReceipt(preview, v)} className="rounded-lg border border-nx-line px-4 py-2.5 hover:border-nx-cyan hover:text-nx-cyan">{tx("Imprimer un essai")}</button>
            <button onClick={() => onSave(v)} className="flex-1 rounded-lg bg-nx-cyan px-4 py-2.5 font-semibold text-nx-bg">{tx("Enregistrer")}</button>
          </div>
        </div>
        <div>
          <div className="mb-1 text-xs text-nx-mute">{tx("Aperçu")}</div>
          <iframe title={tx("Aperçu du ticket")} srcDoc={receiptHtml(preview, v)}
                  className="h-[440px] w-full rounded-lg border border-nx-line bg-white" />
        </div>
      </div>
    </Modal>
  );
}

function JournalModal({ settings, onClose }: { settings: ReceiptSettings; onClose: () => void }) {
  const [list, setList] = useState<Receipt[] | null>(null);
  useEffect(() => { recentReceipts<Receipt>(30).then(setList); }, []);
  return (
    <Modal title={tx("Derniers tickets de ce poste")} onClose={onClose} wide>
      {!list ? <p className="text-sm text-nx-mute">{tx("Chargement…")}</p> : list.length === 0 ? (
        <p className="text-sm text-nx-mute">{tx("Aucun ticket enregistré sur ce poste.")}</p>
      ) : (
        <div className="max-h-[60vh] overflow-y-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-[10px] uppercase tracking-[0.16em] text-nx-mute">
              <tr><th className="py-2">{tx("Ticket")}</th><th>{tx("Heure")}</th><th>{tx("Paiement")}</th><th className="text-right">{tx("Total")}</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-nx-line/60">
              {list.map((r) => (
                <tr key={r.number}>
                  <td className="py-2 font-mono text-xs">{r.number}{r.offline && <span className="ml-2 rounded border border-nx-amber/50 px-1 font-sans text-[10px] text-nx-amber">{tx("hors ligne")}</span>}</td>
                  <td className="text-nx-mute">{new Date(r.sold_at).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" })}</td>
                  <td>{r.payments.map(paymentLabel).join(", ")}</td>
                  <td className="text-right tabular-nums">{htg(r.total)}</td>
                  <td className="pl-3 text-right">
                    <button onClick={() => printReceipt(r, settings, { duplicate: true })} className="rounded border border-nx-line px-2 py-1 text-xs hover:border-nx-cyan hover:text-nx-cyan">{tx("Réimprimer")}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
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

function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}
           className={`w-full ${wide ? "max-w-3xl" : "max-w-md"} rounded-xl border border-nx-line bg-nx-panel p-6 text-nx-ink shadow-glow`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} className="text-nx-mute hover:text-nx-ink" aria-label={tx("Fermer")}>✕</button>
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
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }
  return (
    <Modal title={tx("Entrée ou sortie d'espèces")} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div className="grid grid-cols-2 gap-2">
          {(["out", "in"] as const).map((d) => (
            <button key={d} onClick={() => setDirection(d)}
                    className={`rounded-lg border px-3 py-2 ${direction === d ? "border-nx-cyan bg-nx-cyan/10 text-nx-cyan" : "border-nx-line"}`}>
              {d === "out" ? tx("Sortie (dépôt banque…)") : tx("Entrée (appoint…)")}
            </button>
          ))}
        </div>
        <label className="block"><span className="text-nx-mute">{tx("Montant (HTG)")}</span>
          <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        <label className="block"><span className="text-nx-mute">{tx("Motif")}</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder={tx("ex. Dépôt à la banque")} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        <p className="text-xs text-nx-mute">{tx("Une dépense (carburant, fournitures…) s'enregistre plutôt dans Finance, en choisissant cette caisse : la sortie y est créée automatiquement.")}</p>
        {err && <p className="text-nx-hot">{err}</p>}
        <button onClick={save} disabled={!(Number(amount) > 0) || reason.trim().length < 2}
                className="w-full rounded-lg bg-nx-cyan px-4 py-2.5 font-semibold text-nx-bg disabled:opacity-40">{tx("Enregistrer")}</button>
      </div>
    </Modal>
  );
}

function CloseModal({ session, blocked, onClose, onDone }: { session: CashSession; blocked: string | null; onClose: () => void; onDone: () => void }) {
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
    } catch (e: any) { setErr(e?.message ?? tx("Erreur")); }
  }
  return (
    <Modal title={tx("Clôturer la caisse")} onClose={onClose}>
      <div className="space-y-3 text-sm">
        <div className="flex justify-between rounded-lg border border-nx-line bg-nx-panel2 px-3 py-2">
          <span className="text-nx-mute">{tx("Espèces attendues")}</span><strong className="tabular-nums">{htg(expected)}</strong>
        </div>
        <label className="block"><span className="text-nx-mute">{tx("Espèces comptées (HTG)")}</span>
          <input autoFocus inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)}
                 className="mt-1 w-full rounded-lg border px-3 py-2 text-lg tabular-nums" /></label>
        {diff !== null && (
          <p className={diff === 0 ? "text-nx-ok" : Math.abs(diff) <= 5 ? "text-nx-amber" : "text-nx-hot"}>
            {diff === 0 ? tx("Caisse juste.") : tx("Écart : {0}{1} {2}", diff > 0 ? "+" : "", htg(diff), diff > 0 ? "(excédent)" : "(manquant)")}
          </p>
        )}
        <label className="block"><span className="text-nx-mute">{tx("Justification")} {diff !== null && Math.abs(diff) > 5 ? "(obligatoire)" : "(facultatif)"}</span>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} className="mt-1 w-full rounded-lg border px-3 py-2" /></label>
        {blocked && <p className="rounded-lg border border-nx-amber/50 bg-nx-amber/10 px-3 py-2 text-nx-amber">{blocked}</p>}
        {err && <p className="text-nx-hot">{err}</p>}
        <button onClick={close} disabled={counted === "" || !!blocked}
                className="w-full rounded-lg bg-nx-hot px-4 py-2.5 font-semibold text-white disabled:opacity-40">{tx("Clôturer la session")}</button>
      </div>
    </Modal>
  );
}
