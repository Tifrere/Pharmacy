/* Caisse hors ligne : copie locale du catalogue (IndexedDB), file des ventes faites pendant une
   coupure et synchronisation idempotente vers POST /api/v1/pos/sync. Les ventes restent sur le
   poste tant que le serveur ne les a pas accusées : rien n'est perdu si le courant tombe. */
import { API, ApiError, apiFetch, isNetworkError } from "./api";

const DB_NAME = "neurynex-caisse";
const STORES = ["kv", "outbox", "receipts", "rejected"] as const;
type Store = (typeof STORES)[number];

export type PackItem = {
  item_type: "medication" | "product"; item_id: string; name: string; code: string | null;
  barcode: string | null; dci: string | null; strength: string | null; unit_price: number; tax_rate: number;
  promotion: { name: string; type: "percent" | "amount"; value: number; valid_to: string | null } | null;
  available: number; requires_prescription: boolean; is_controlled: boolean;
};
export type Pack = {
  generated_at: string;
  warehouse: { id: string; name: string; code: string; address: string | null };
  pharmacy_name: string; cashier_name: string; htg_per_usd: number; items: PackItem[];
};
export type OfflineLine = {
  item_type: string; item_id: string; quantity: number; unit_price: number; tax_rate: number; discount: number;
};
export type OfflinePayment = { method: string; amount: number; reference: string | null; provider: string | null };
export type OutboxSale = {
  sync_id: string; sale_number: string; sold_at: string; warehouse_id: string; cash_session_id: string | null;
  lines: OfflineLine[]; payments: OfflinePayment[]; discount: number; total: number;
};
export type RejectedSale = { sync_id: string; sale_number: string; total: number; sold_at: string; error: string };
export type SyncReport = {
  offline: boolean; created: number; duplicates: number; rejected: number; warnings: { sale_number: string; text: string }[];
};

/* ---------------------------------------------------------------- IndexedDB */

let dbPromise: Promise<IDBDatabase> | null = null;

function db(): Promise<IDBDatabase> {
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const d = req.result;
        if (!d.objectStoreNames.contains("kv")) d.createObjectStore("kv");
        if (!d.objectStoreNames.contains("outbox")) d.createObjectStore("outbox", { keyPath: "sync_id" });
        if (!d.objectStoreNames.contains("receipts")) d.createObjectStore("receipts", { keyPath: "number" });
        if (!d.objectStoreNames.contains("rejected")) d.createObjectStore("rejected", { keyPath: "sync_id" });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => { dbPromise = null; reject(req.error); };
    });
  }
  return dbPromise;
}

async function run<T>(store: Store, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest | void): Promise<T> {
  const d = await db();
  return new Promise<T>((resolve, reject) => {
    const tx = d.transaction(store, mode);
    const r = fn(tx.objectStore(store));
    tx.oncomplete = () => resolve((r ? r.result : undefined) as T);
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

const get = <T>(store: Store, key: IDBValidKey) => run<T | undefined>(store, "readonly", (s) => s.get(key));
const all = <T>(store: Store) => run<T[]>(store, "readonly", (s) => s.getAll());
const put = (store: Store, value: unknown, key?: IDBValidKey) => run<void>(store, "readwrite", (s) => s.put(value, key));
const del = (store: Store, key: IDBValidKey) => run<void>(store, "readwrite", (s) => s.delete(key));

export const kvGet = <T>(key: string) => get<T>("kv", key).catch(() => undefined);
export const kvSet = (key: string, value: unknown) => put("kv", value, key).catch(() => {});

/* ---------------------------------------------------------------- catalogue local */

export async function fetchPack(warehouseId: string): Promise<Pack> {
  const pack = await apiFetch<Pack>(`/api/v1/pos/offline-pack?warehouse_id=${warehouseId}`);
  // Le stock local doit tenir compte des ventes pas encore synchronisées
  const pending = await pendingSales();
  for (const s of pending.filter((p) => p.warehouse_id === warehouseId)) applyToPack(pack, s.lines);
  await kvSet(`pack:${warehouseId}`, pack);
  return pack;
}

export const loadPack = (warehouseId: string) => kvGet<Pack>(`pack:${warehouseId}`);

/** Retire du stock local les quantités vendues (vente hors ligne, ou en ligne avant le prochain rechargement). */
export function applyToPack(pack: Pack, lines: { item_id: string; quantity: number }[]) {
  for (const l of lines) {
    const it = pack.items.find((i) => i.item_id === l.item_id);
    if (it) it.available = Math.max(0, it.available - l.quantity);
  }
}

export async function decrementPack(warehouseId: string, lines: { item_id: string; quantity: number }[]) {
  const pack = await loadPack(warehouseId);
  if (!pack) return null;
  applyToPack(pack, lines);
  await kvSet(`pack:${warehouseId}`, pack);
  return pack;
}

const fold = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Recherche hors ligne : code-barres exact d'abord, puis nom, code ou DCI. */
export function searchPack(pack: Pack, term: string, limit = 20) {
  const t = fold(term.trim());
  if (!t) return [];
  const exact = pack.items.filter((i) => i.barcode && i.barcode === term.trim());
  const rest = pack.items.filter((i) => !exact.includes(i) && [i.name, i.code, i.dci, i.barcode]
    .some((v) => v && fold(v).includes(t)));
  return [...exact.map((i) => ({ ...i, exact_barcode: true })), ...rest.map((i) => ({ ...i, exact_barcode: false }))]
    .slice(0, limit);
}

/* ---------------------------------------------------------------- file des ventes */

export function newSyncId(): string {
  const c: Crypto = globalThis.crypto;
  if (typeof c.randomUUID === "function") return c.randomUUID();
  const b = c.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Numéro de ticket hors ligne, unique par poste : HL-<dépôt>-<aammjj>-<hhmmss><2 lettres>. */
export function offlineNumber(warehouseCode: string, at = new Date()): string {
  const code = (warehouseCode || "PDV").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 6) || "PDV";
  const p = (n: number) => String(n).padStart(2, "0");
  const d = `${p(at.getFullYear() % 100)}${p(at.getMonth() + 1)}${p(at.getDate())}`;
  const t = `${p(at.getHours())}${p(at.getMinutes())}${p(at.getSeconds())}`;
  const r = Array.from(crypto.getRandomValues(new Uint8Array(2)), (x) => "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"[x % 32]).join("");
  return `HL-${code}-${d}-${t}${r}`;
}

export const queueSale = (s: OutboxSale) => put("outbox", s);
export const pendingSales = () => all<OutboxSale>("outbox").catch(() => [] as OutboxSale[]);
export const rejectedSales = () => all<RejectedSale>("rejected").catch(() => [] as RejectedSale[]);
export const dismissRejected = (syncId: string) => del("rejected", syncId);

let syncing: Promise<SyncReport> | null = null;

/** Envoie la file au serveur par paquets de 100. Une vente n'est retirée du poste qu'une fois accusée. */
export function syncOutbox(): Promise<SyncReport> {
  if (!syncing) syncing = doSync().finally(() => { syncing = null; });
  return syncing;
}

async function doSync(): Promise<SyncReport> {
  const report: SyncReport = { offline: false, created: 0, duplicates: 0, rejected: 0, warnings: [] };
  const pending = (await pendingSales()).sort((a, b) => a.sold_at.localeCompare(b.sold_at));
  for (let i = 0; i < pending.length; i += 100) {
    const chunk = pending.slice(i, i + 100);
    let res: { results: { sync_id: string; status: string; sale_number?: string; warnings?: string[]; error?: string }[] };
    try {
      res = await apiFetch("/api/v1/pos/sync", {
        method: "POST",
        body: JSON.stringify({ sales: chunk.map(({ total: _t, ...s }) => s) }),
      });
    } catch (e) {
      if (isNetworkError(e)) { report.offline = true; return report; }
      throw e;
    }
    for (const r of res.results) {
      const sale = chunk.find((s) => s.sync_id === r.sync_id);
      if (!sale) continue;
      if (r.status === "rejected") {
        report.rejected += 1;
        await put("rejected", { sync_id: sale.sync_id, sale_number: sale.sale_number, total: sale.total,
                                sold_at: sale.sold_at, error: r.error ?? "Refusée" } satisfies RejectedSale);
      } else {
        if (r.status === "created") report.created += 1; else report.duplicates += 1;
        for (const w of r.warnings ?? []) report.warnings.push({ sale_number: sale.sale_number, text: w });
      }
      await del("outbox", sale.sync_id);
    }
  }
  return report;
}

/** Le serveur répond-il ? (navigator.onLine ne voit pas une box Internet sans liaison.) */
export async function pingApi(timeoutMs = 5000): Promise<boolean> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(`${API}/health`, { cache: "no-store", signal: ctrl.signal });
    return r.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(t);
  }
}

export { ApiError };

/* ---------------------------------------------------------------- journal des tickets */

export async function saveReceipt<T extends { number: string; sold_at: string }>(r: T) {
  await put("receipts", r).catch(() => {});
  const list = await all<T>("receipts").catch(() => [] as T[]);
  if (list.length > 60) {
    const old = list.sort((a, b) => a.sold_at.localeCompare(b.sold_at)).slice(0, list.length - 60);
    for (const o of old) await del("receipts", o.number).catch(() => {});
  }
}

export async function recentReceipts<T extends { sold_at: string }>(limit = 30): Promise<T[]> {
  const list = await all<T>("receipts").catch(() => [] as T[]);
  return list.sort((a, b) => b.sold_at.localeCompare(a.sold_at)).slice(0, limit);
}

/** Enregistre le service worker (copie locale de l'application pour rouvrir la caisse sans Internet). */
export function registerServiceWorker() {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js")
    .then(() => navigator.serviceWorker.ready)
    .then(() => cacheLoadedAssets())
    .catch(() => {});
}

/** Les fichiers chargés avant que le service worker ne prenne la main sont mis en cache tout de suite :
    sans cela, la première coupure après l'installation rouvrirait une page sans styles ni scripts. */
async function cacheLoadedAssets() {
  if (!("caches" in window)) return;
  const origin = window.location.origin;
  const urls = new Set<string>([window.location.pathname]);
  for (const e of performance.getEntriesByType("resource")) {
    const u = new URL(e.name);
    if (u.origin === origin && u.pathname.startsWith("/_next/") && !u.pathname.includes("hot-update")) urls.add(u.pathname + u.search);
  }
  document.querySelectorAll<HTMLScriptElement>("script[src]").forEach((el) => {
    const u = new URL(el.src, origin);
    if (u.origin === origin) urls.add(u.pathname + u.search);
  });
  document.querySelectorAll<HTMLLinkElement>("link[rel=stylesheet][href]").forEach((el) => {
    const u = new URL(el.href, origin);
    if (u.origin === origin) urls.add(u.pathname + u.search);
  });
  const cache = await caches.open("nx-shell-v1");
  await Promise.all([...urls].map(async (u) => {
    if (!(await cache.match(u))) await cache.add(u).catch(() => {});
  }));
}
