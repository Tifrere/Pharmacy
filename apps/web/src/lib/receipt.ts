import { getLang, locale, tx } from "@/lib/i18n";
/* Tickets de caisse : mise en page pour imprimante thermique 58 / 80 mm ou feuille A4, imprimés
   par une iframe cachée (fonctionne aussi hors ligne). Réglages gardés sur le poste. */

export type ReceiptLine = { name: string; quantity: number; unit_price: number; tax_rate: number; promo: number; total: number };
export type ReceiptPayment = { method: string; provider: string | null; amount: number; reference: string | null; verify?: boolean };
export type Receipt = {
  number: string; sold_at: string; offline: boolean;
  pharmacy: string; warehouse: string; address: string | null; cashier: string; register: string | null;
  lines: ReceiptLine[]; subtotal: number; tax: number; promo: number; total: number; rate: number;
  payments: ReceiptPayment[]; tendered: number | null; change: number;
};
export type ReceiptSettings = {
  paper: "58" | "80" | "a4"; header: string; footer: string; autoPrint: boolean; showUsd: boolean;
};

const KEY = "nx_receipt_settings";
export const DEFAULT_SETTINGS: ReceiptSettings = {
  paper: "80",
  header: "",
  footer: tx("Merci de votre visite.\nConservez ce ticket pour tout échange."),
  autoPrint: false,
  showUsd: true,
};

export function loadSettings(): ReceiptSettings {
  if (typeof window === "undefined") return DEFAULT_SETTINGS;
  try {
    return { ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem(KEY) ?? "{}") };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(s: ReceiptSettings) {
  localStorage.setItem(KEY, JSON.stringify(s));
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
const num = (v: number) => new Intl.NumberFormat(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v).replace(/\u202f|\u00a0/g, " ");
const qty = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(2));
const PROVIDER: Record<string, string> = { moncash: "MonCash", natcash: "NatCash" };
const METHOD: Record<string, string> = { cash: tx("Espèces"), card: tx("Carte"), mobile: tx("Mobile"), insurance: tx("Assurance") };

export function paymentLabel(p: { method: string; provider: string | null }) {
  return p.method === "mobile" && p.provider ? PROVIDER[p.provider] ?? p.provider : METHOD[p.method] ?? p.method;
}

/** Document HTML complet du ticket. */
export function receiptHtml(r: Receipt, s: ReceiptSettings, opts: { duplicate?: boolean } = {}): string {
  const width = s.paper === "58" ? "58mm" : s.paper === "80" ? "80mm" : "190mm";
  const page = s.paper === "a4" ? "size: A4; margin: 12mm;" : `size: ${width} auto; margin: 0;`;
  const font = s.paper === "58" ? "10.5px" : s.paper === "80" ? "12px" : "13px";
  const lines = (txt: string) => txt.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => `<div>${esc(l)}</div>`).join("");
  const date = new Date(r.sold_at);
  const when = `${date.toLocaleDateString(locale())} ${date.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" })}`;
  const row = (k: string, v: string, cls = "") => `<div class="row ${cls}"><span>${k}</span><span>${v}</span></div>`;

  const body = r.lines.map((l) => `
    <div class="item">
      <div class="name">${esc(l.name)}</div>
      ${row(`${qty(l.quantity)} × ${num(l.unit_price)}${l.tax_rate ? ` <small>TCA ${l.tax_rate}%</small>` : ""}`, num(l.total))}
      ${l.promo > 0 ? row(`<small>${tx("Promotion")}</small>`, `<small>−${num(l.promo)}</small>`) : ""}
    </div>`).join("");

  const pays = r.payments.map((p) => `
    ${row(esc(paymentLabel(p)), num(p.amount))}
    ${p.reference ? `<div class="ref">${tx("Réf.")} ${esc(p.reference)}${p.verify ? ` (${tx("à vérifier")})` : ""}</div>` : ""}`).join("");

  return `<!doctype html><html lang="${getLang()}"><head><meta charset="utf-8"><title>Ticket ${esc(r.number)}</title>
<style>
  @page { ${page} }
  * { box-sizing: border-box; }
  body { margin: 0; color: #000; background: #fff; font: ${font}/1.35 ui-monospace, "DejaVu Sans Mono", Menlo, Consolas, monospace; }
  .t { width: ${width}; padding: ${s.paper === "a4" ? "0" : "3mm 3mm 6mm"}; margin: 0 auto; }
  .c { text-align: center; }
  .shop { font-size: 1.35em; font-weight: 700; }
  .sep { border-top: 1px dashed #000; margin: 6px 0; }
  .row { display: flex; justify-content: space-between; gap: 8px; }
  .row span:last-child { white-space: nowrap; text-align: right; }
  .item { margin: 3px 0; }
  .name { font-weight: 600; word-break: break-word; }
  .total { font-size: 1.3em; font-weight: 700; margin-top: 3px; }
  .ref, small { font-size: .85em; }
  .ref { padding-left: 8px; }
  .badge { border: 1px solid #000; padding: 1px 6px; display: inline-block; margin-top: 4px; font-weight: 700; }
  .muted { font-size: .85em; }
</style></head><body><div class="t">
  <div class="c">
    <div class="shop">${esc(r.pharmacy || tx("Pharmacie"))}</div>
    ${r.warehouse ? `<div>${esc(r.warehouse)}</div>` : ""}
    ${r.address ? `<div class="muted">${esc(r.address)}</div>` : ""}
    ${lines(s.header)}
    ${opts.duplicate ? `<div class="badge">${tx("DUPLICATA")}</div>` : ""}
    ${r.offline ? `<div class="badge">${tx("VENTE HORS LIGNE")}</div>` : ""}
  </div>
  <div class="sep"></div>
  ${row(tx("Ticket"), esc(r.number))}
  ${row(tx("Date"), esc(when))}
  ${row(tx("Caissier"), esc(r.cashier || "—"))}
  ${r.register ? row(tx("Caisse"), esc(r.register)) : ""}
  <div class="sep"></div>
  ${body}
  <div class="sep"></div>
  ${row(tx("Sous-total"), num(r.subtotal))}
  ${r.tax > 0 ? row("TCA", num(r.tax)) : ""}
  ${r.promo > 0 ? row(tx("Promotions"), `−${num(r.promo)}`) : ""}
  ${row(tx("TOTAL HTG"), num(r.total), "total")}
  ${s.showUsd && r.rate > 0 ? row(`<small>≈ USD (${tx("taux")} ${num(r.rate)})</small>`, `<small>$${num(r.total / r.rate)}</small>`) : ""}
  <div class="sep"></div>
  ${pays}
  ${r.tendered != null && r.tendered > 0 ? row(tx("Reçu"), num(r.tendered)) : ""}
  ${r.change > 0 ? row(tx("Monnaie rendue"), num(r.change)) : ""}
  <div class="sep"></div>
  <div class="c">${lines(s.footer)}</div>
  ${r.offline ? `<div class="c muted" style="margin-top:4px">${tx("Enregistrée pendant une coupure, transmise dès le retour de la connexion.")}</div>` : ""}
</div></body></html>`;
}

/** Imprime par une iframe cachée : pas de fenêtre surgissante, marche hors ligne. */
export function printReceipt(r: Receipt, s: ReceiptSettings, opts: { duplicate?: boolean } = {}) {
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  frame.srcdoc = receiptHtml(r, s, opts);
  frame.onload = () => {
    const w = frame.contentWindow;
    if (!w) return;
    w.focus();
    w.print();
    setTimeout(() => frame.remove(), 60_000);
  };
  document.body.appendChild(frame);
}
