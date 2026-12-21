"use client";
import { tx, locale } from "@/lib/i18n";
/* Module Dépenses : types, formats et petits éléments partagés. */
import { useEffect } from "react";
import { API } from "@/lib/api";
import { getFreshToken } from "@/lib/auth";

export type Cat = { id: string; code: string; name: string; nature: "fixed" | "variable"; is_system: boolean; is_active: boolean; sort_order: number };
export type CatTree = Cat & { subcategories: Cat[] };
export type Meta = {
  categories: CatTree[];
  payees: { id: string; name: string; kind: string }[];
  sites: { id: string; name: string }[];
  currencies: string[]; usd_rate: number;
  statuses: Record<string, string>; methods: Record<string, string>; sources: Record<string, string>;
  frequencies: Record<string, string>;
  settings: { approval_threshold: number | null; self_approval: boolean; budget_alert_pct: number; receipt_required_above: number | null };
  can: { write: boolean; approve: boolean; manage: boolean };
};
export type Expense = {
  id: string; number: string; expense_date: string; due_date: string | null; payment_date: string | null;
  category: string; category_label: string; subcategory_id: string | null; subcategory_label: string | null;
  description: string; payee_id: string | null; payee: string | null; amount: number; amount_currency: number;
  currency: string; exchange_rate: number; nature: "fixed" | "variable"; status: string; status_label: string;
  paid_amount: number; remaining: number; payment_method: string; funding_source: string | null;
  warehouse_id: string | null; site: string | null; reference: string | null; notes: string | null;
  recurrence_id: string | null; created_by: string | null; approved_by: string | null; approved_at: string | null;
  rejection_reason: string | null; cancel_reason: string | null; overdue: boolean; attachments: number;
};
export type Detail = Expense & {
  payments: { id: string; paid_on: string; amount: number; amount_currency: number; currency: string; method: string;
              method_label: string; source: string; source_label: string; reference: string | null; by: string | null; from_cash: boolean }[];
  attachment_list: { id: string; filename: string; content_type: string; size: number; uploaded_at: string; by: string | null }[];
  history: { at: string; action: string; by: string | null; payload: Record<string, unknown> }[];
};

const nf = (d = 0) => new Intl.NumberFormat(locale(), { minimumFractionDigits: d, maximumFractionDigits: d });
export const htg = (v: number | null | undefined) => (v == null ? "—" : `${nf(0).format(v)} HTG`);
export const money = (v: number, cur: string) => (cur === "HTG" ? htg(v) : `${nf(2).format(v)} ${cur}`);
export const kG = (v: number) => (Math.abs(v) >= 1_000_000 ? `${nf(1).format(v / 1e6)} M` : Math.abs(v) >= 1000 ? `${nf(0).format(v / 1000)} k` : nf(0).format(v));
export const pct = (v: number | null | undefined) => (v == null ? "—" : `${nf(1).format(v)} %`);
export const dfr = (iso: string | null | undefined) => (iso ? new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString(locale()) : "—");
export const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
export const MONTHS = Array.from({ length: 12 }, (_, i) => new Date(2026, i, 15).toLocaleDateString(locale(), { month: "short" }));

export const STATUS_STYLE: Record<string, string> = {
  draft: "border-nx-line text-nx-mute", pending: "border-nx-amber/60 text-nx-amber", validated: "border-nx-cyan/50 text-nx-cyan",
  partial: "border-violet-300/50 text-violet-300", paid: "border-nx-ok/50 text-nx-ok", cancelled: "border-nx-line text-nx-mute line-through",
};

export const inputCls = "w-full rounded border border-nx-line bg-nx-bg px-2 py-1.5 text-sm outline-none focus:border-nx-cyan";

export function Field({ label, children, hint, className = "" }: { label: string; children: React.ReactNode; hint?: React.ReactNode; className?: string }) {
  return (
    <label className={`block text-sm ${className}`}>
      <span className="text-xs text-nx-mute">{label}</span>
      <div className="mt-1">{children}</div>
      {hint && <span className="mt-0.5 block text-[11px] text-nx-mute">{hint}</span>}
    </label>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4" onClick={onClose}>
      <div role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}
           className={`my-8 w-full ${wide ? "max-w-4xl" : "max-w-xl"} rounded-xl border border-nx-line bg-nx-panel p-6 text-nx-ink shadow-glow`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} className="text-nx-mute hover:text-nx-ink" aria-label={tx("Fermer")}>✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}

/** Ouvre un justificatif (requête authentifiée, puis affichage dans un nouvel onglet). */
export async function openAttachment(id: string, filename: string) {
  const token = await getFreshToken();
  const r = await fetch(`${API}/api/v1/expenses/attachments/${id}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!r.ok) return;
  const url = URL.createObjectURL(await r.blob());
  const w = window.open(url, "_blank");
  if (!w) {
    const a = document.createElement("a");
    a.href = url; a.download = filename; a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export async function uploadAttachment(expenseId: string, file: File) {
  const token = await getFreshToken();
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`${API}/api/v1/expenses/${expenseId}/attachments`, {
    method: "POST", body: fd, headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!r.ok) {
    const b = await r.json().catch(() => ({}));
    throw new Error(typeof b.detail === "string" ? b.detail : `HTTP ${r.status}`);
  }
  return r.json();
}
