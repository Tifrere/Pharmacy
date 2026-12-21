"use client";
import { tx, locale } from "@/lib/i18n";
/* Liste des dépenses, formulaire de saisie et fiche détaillée (validation, paiements, justificatifs, historique). */
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { Notice, Pill, btn, btnMain } from "@/components/intel/ui";
import {
  Detail, Expense, Field, Meta, Modal, STATUS_STYLE, dfr, htg, inputCls, money, openAttachment, today, uploadAttachment,
} from "./common";

type Session = { id: string; register_name: string | null; opened_by_name: string | null; warehouse_id: string | null };
const err = (e: unknown) => (e instanceof Error ? e.message : tx("Erreur"));

/* ------------------------------------------------------------------ formulaire */

type FormState = {
  expense_date: string; due_date: string; category: string; subcategory_id: string; description: string; payee_id: string;
  amount: string; currency: string; exchange_rate: string; nature: "" | "fixed" | "variable"; payment_method: string;
  funding_source: string; warehouse_id: string; reference: string; notes: string; recurrence: string;
  pay_now: boolean; pay_source: string; pay_cash_session_id: string;
};

export function ExpenseForm({ meta, edit, onClose, onSaved }: {
  meta: Meta; edit?: Detail | null; onClose: () => void; onSaved: (id: string | null) => void;
}) {
  const [f, setF] = useState<FormState>(() => edit ? {
    expense_date: edit.expense_date, due_date: edit.due_date ?? "", category: edit.category, subcategory_id: edit.subcategory_id ?? "",
    description: edit.description, payee_id: edit.payee_id ?? "", amount: String(edit.amount_currency), currency: edit.currency,
    exchange_rate: edit.currency === "HTG" ? "" : String(edit.exchange_rate), nature: edit.nature, payment_method: edit.payment_method,
    funding_source: edit.funding_source ?? "", warehouse_id: edit.warehouse_id ?? "", reference: edit.reference ?? "",
    notes: edit.notes ?? "", recurrence: "", pay_now: false, pay_source: "", pay_cash_session_id: "",
  } : {
    expense_date: today(), due_date: "", category: meta.categories[0]?.code ?? "", subcategory_id: "", description: "",
    payee_id: "", amount: "", currency: "HTG", exchange_rate: "", nature: "", payment_method: "cash", funding_source: "",
    warehouse_id: "", reference: "", notes: "", recurrence: "", pay_now: false, pay_source: "cash_register", pay_cash_session_id: "",
  });
  const [file, setFile] = useState<File | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setF((s) => ({ ...s, [k]: v }));

  const cat = meta.categories.find((c) => c.code === f.category);
  const subs = cat?.subcategories.filter((s) => s.is_active) ?? [];
  const nature = f.nature || cat?.nature || "variable";
  const rate = f.currency === "HTG" ? 1 : f.currency === "USD" && !f.exchange_rate ? meta.usd_rate : Number(f.exchange_rate || 0);
  const amountHtg = Number(f.amount || 0) * rate;
  const threshold = meta.settings.approval_threshold;
  const needsApproval = threshold != null && amountHtg >= threshold && !(meta.can.approve && meta.settings.self_approval);
  const receiptNeeded = meta.settings.receipt_required_above != null && amountHtg >= meta.settings.receipt_required_above;
  const recurring = !!f.recurrence;

  useEffect(() => {
    if (!f.pay_now || f.pay_source !== "cash_register") return;
    apiFetch<Session[]>("/api/v1/cash/sessions/current").then((s) => {
      setSessions(s);
      setF((x) => (x.pay_cash_session_id || !s.length ? x : { ...x, pay_cash_session_id: s[0].id }));
    }).catch(() => setSessions([]));
  }, [f.pay_now, f.pay_source]);

  async function save(submit: boolean) {
    setBusy(true); setMsg(null);
    const base = {
      expense_date: f.expense_date, due_date: f.due_date || null, category: f.category, subcategory_id: f.subcategory_id || null,
      description: f.description.trim(), payee_id: f.payee_id || null, amount: Number(f.amount), currency: f.currency,
      exchange_rate: f.currency === "HTG" ? null : f.exchange_rate ? Number(f.exchange_rate) : null,
      nature: f.nature || null, payment_method: f.payment_method, funding_source: f.funding_source || null,
      warehouse_id: f.warehouse_id || null, reference: f.reference || null, notes: f.notes || null,
    };
    try {
      if (edit) {
        const d = await apiFetch<Detail>(`/api/v1/expenses/${edit.id}`, { method: "PATCH", body: JSON.stringify(base) });
        if (file) await uploadAttachment(d.id, file);
        if (submit && d.status === "draft") await apiFetch(`/api/v1/expenses/${d.id}/submit`, { method: "POST" });
        onSaved(d.id);
      } else if (recurring) {
        await apiFetch("/api/v1/expenses/recurrences", { method: "POST", body: JSON.stringify({
          description: base.description, category: base.category, subcategory_id: base.subcategory_id, payee_id: base.payee_id,
          warehouse_id: base.warehouse_id, amount: base.amount, currency: f.currency === "USD" ? "USD" : "HTG", nature,
          payment_method: base.payment_method, frequency: f.recurrence, start_date: f.expense_date, end_date: null,
          due_days: f.due_date ? Math.max(0, Math.round((+new Date(f.due_date) - +new Date(f.expense_date)) / 86400000)) : 0,
          auto_validate: true, is_active: true,
        }) });
        onSaved(null);
      } else {
        const d = await apiFetch<Detail>("/api/v1/expenses", { method: "POST", body: JSON.stringify({
          ...base, submit, pay_now: submit && f.pay_now && !needsApproval,
          pay_source: f.pay_now ? f.pay_source : null,
          pay_cash_session_id: f.pay_now && f.pay_source === "cash_register" ? f.pay_cash_session_id || null : null,
        }) });
        if (file) {
          try { await uploadAttachment(d.id, file); }
          catch (e) { setMsg(tx("Dépense {0} enregistrée, mais le justificatif n'a pas été joint : {1}", d.number, err(e))); setBusy(false); return; }
        }
        onSaved(d.id);
      }
    } catch (e) { setMsg(err(e)); }
    setBusy(false);
  }

  const valid = f.description.trim().length >= 2 && Number(f.amount) > 0 && f.category && (f.currency === "HTG" || f.currency === "USD" || Number(f.exchange_rate) > 0);

  return (
    <Modal title={edit ? tx("Modifier {0}", edit.number) : tx("Nouvelle dépense")} onClose={onClose} wide>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label={tx("Référence")}>
          <input className={inputCls} disabled value={edit ? edit.number : "Attribuée à l'enregistrement (DEP-AAAA-…)"} />
        </Field>
        <Field label={tx("Date de la dépense")}><input type="date" className={inputCls} value={f.expense_date} onChange={(e) => set("expense_date", e.target.value)} /></Field>
        <Field label={tx("Échéance de paiement")} hint={tx("Vide = le jour même")}><input type="date" className={inputCls} value={f.due_date} onChange={(e) => set("due_date", e.target.value)} /></Field>
        <Field label={tx("Catégorie")}>
          <select className={inputCls} value={f.category} onChange={(e) => setF((s) => ({ ...s, category: e.target.value, subcategory_id: "", nature: "" }))}>
            {meta.categories.filter((c) => c.is_active || c.code === f.category).map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
        </Field>
        <Field label={tx("Sous-catégorie")}>
          <select className={inputCls} value={f.subcategory_id} onChange={(e) => set("subcategory_id", e.target.value)}>
            <option value="">—</option>
            {subs.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Field>
        <Field label={tx("Nature")}>
          <select className={inputCls} value={f.nature} onChange={(e) => set("nature", e.target.value as FormState["nature"])}>
            <option value="">{tx("Selon la catégorie (")}{cat?.nature === "fixed" ? "fixe" : "variable"})</option>
            <option value="fixed">{tx("Fixe")}</option><option value="variable">{tx("Variable")}</option>
          </select>
        </Field>
        <Field label={tx("Description")} className="sm:col-span-2"><input className={inputCls} value={f.description} onChange={(e) => set("description", e.target.value)} placeholder={tx("Ex. Gazoline pour la génératrice")} /></Field>
        <Field label={tx("Bénéficiaire")}>
          <select className={inputCls} value={f.payee_id} onChange={(e) => set("payee_id", e.target.value)}>
            <option value="">—</option>
            {meta.payees.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </Field>
        <Field label={tx("Montant")}><input type="number" min="0" step="0.01" className={inputCls} value={f.amount} onChange={(e) => set("amount", e.target.value)} /></Field>
        <Field label={tx("Devise")}>
          <select className={inputCls} value={f.currency} onChange={(e) => set("currency", e.target.value)}>
            {meta.currencies.map((c) => <option key={c}>{c}</option>)}
          </select>
        </Field>
        <Field label={tx("Taux (HTG pour 1)")} hint={f.currency === "USD" ? tx("Vide = taux du jour ({0})", meta.usd_rate) : f.currency === "HTG" ? tx("Sans objet") : tx("Obligatoire pour cette devise")}>
          <input type="number" min="0" step="0.0001" className={inputCls} disabled={f.currency === "HTG"} value={f.exchange_rate} onChange={(e) => set("exchange_rate", e.target.value)} />
        </Field>
        <Field label={tx("Mode de paiement")}>
          <select className={inputCls} value={f.payment_method} onChange={(e) => set("payment_method", e.target.value)}>
            {Object.entries(meta.methods).filter(([k]) => k !== "mobile").map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Field>
        <Field label={tx("Source de financement")}>
          <select className={inputCls} value={f.funding_source} onChange={(e) => set("funding_source", e.target.value)}>
            <option value="">—</option>
            {Object.entries(meta.sources).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Field>
        <Field label={tx("Pharmacie ou dépôt")}>
          <select className={inputCls} value={f.warehouse_id} onChange={(e) => set("warehouse_id", e.target.value)}>
            <option value="">{tx("Charge commune")}</option>
            {meta.sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Field>
        <Field label={tx("N° de facture / pièce")}><input className={inputCls} value={f.reference} onChange={(e) => set("reference", e.target.value)} /></Field>
        {!edit && (
          <Field label={tx("Récurrence")} hint={recurring ? tx("Crée un modèle : les occurrences dues sont générées automatiquement.") : undefined}>
            <select className={inputCls} value={f.recurrence} onChange={(e) => set("recurrence", e.target.value)} disabled={!meta.can.manage}>
              <option value="">{tx("Unique")}</option>
              {Object.entries(meta.frequencies).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
        )}
        {!recurring && (
          <Field label={tx("Justificatif{0}", receiptNeeded ? " (exigé pour ce montant)" : "")} hint={tx("PDF ou image, 8 Mo maximum")}>
            <input type="file" accept="application/pdf,image/*" className="text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Field>
        )}
        <Field label={tx("Notes")} className="sm:col-span-2 lg:col-span-3"><textarea rows={2} className={inputCls} value={f.notes} onChange={(e) => set("notes", e.target.value)} /></Field>
      </div>

      {!edit && !recurring && (
        <div className="mt-4 rounded-lg border border-nx-line p-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={f.pay_now} disabled={needsApproval} onChange={(e) => set("pay_now", e.target.checked)} />
            {tx("Déjà payée (enregistrer le paiement maintenant)")}
          </label>
          {needsApproval && <p className="mt-1 text-xs text-nx-amber">{tx("Montant ≥")} {htg(threshold)} {tx(": la dépense part en validation, le paiement se fera ensuite.")}</p>}
          {f.pay_now && (
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <Field label={tx("Payée depuis")}>
                <select className={inputCls} value={f.pay_source} onChange={(e) => set("pay_source", e.target.value)}>
                  {Object.entries(meta.sources).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              </Field>
              {f.pay_source === "cash_register" && (
                <Field label={tx("Session de caisse")} hint={tx("Le paiement crée une sortie d'espèces dans cette session.")}>
                  <select className={inputCls} value={f.pay_cash_session_id} onChange={(e) => set("pay_cash_session_id", e.target.value)}>
                    {!sessions.length && <option value="">{tx("Aucune caisse ouverte")}</option>}
                    {sessions.map((s) => <option key={s.id} value={s.id}>{s.register_name ?? tx("Caisse")} · {s.opened_by_name ?? ""}</option>)}
                  </select>
                </Field>
              )}
            </div>
          )}
        </div>
      )}

      <div className="mt-3 text-sm text-nx-mute">
        {f.amount && <>{tx("Montant comptabilisé :")} <b className="text-nx-ink">{htg(amountHtg)}</b> · {nature === "fixed" ? tx("charge fixe") : tx("charge variable")}</>}
      </div>
      {msg && <div className="mt-3"><Notice kind="error">{msg}</Notice></div>}
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <button className={btn} onClick={onClose}>{tx("Annuler")}</button>
        {!recurring && (!edit || edit.status === "draft") && <button className={btn} disabled={busy || !valid} onClick={() => save(false)}>{tx("Enregistrer en brouillon")}</button>}
        <button className={btnMain} disabled={busy || !valid} onClick={() => save(true)}>
          {recurring ? tx("Créer la dépense récurrente") : edit ? (edit.status === "draft" ? tx("Enregistrer et soumettre") : tx("Enregistrer")) : needsApproval ? tx("Soumettre à validation") : tx("Enregistrer")}
        </button>
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------------ fiche */

export function ExpenseDetail({ id, meta, onClose, onChanged }: { id: string; meta: Meta; onClose: () => void; onChanged: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [msg, setMsg] = useState<{ kind: "error" | "ok"; text: string } | null>(null);
  const [edit, setEdit] = useState(false);
  const [reason, setReason] = useState<{ action: "reject" | "cancel"; text: string } | null>(null);
  const [pay, setPay] = useState<{ amount: string; method: string; source: string; paid_on: string; reference: string; session: string } | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);

  const load = useCallback(() => apiFetch<Detail>(`/api/v1/expenses/${id}`).then(setD).catch((e) => setMsg({ kind: "error", text: err(e) })), [id]);
  useEffect(() => { load(); }, [load]);

  async function act(path: string, body?: unknown, ok?: string) {
    setMsg(null);
    try {
      const r = await apiFetch<Detail | undefined>(`/api/v1/expenses/${id}${path}`, { method: path.includes("/payments/") ? "DELETE" : "POST", body: body ? JSON.stringify(body) : undefined });
      if (r && (r as Detail).id) setD(r as Detail); else await load();
      if (ok) setMsg({ kind: "ok", text: ok });
      onChanged();
      return true;
    } catch (e) { setMsg({ kind: "error", text: err(e) }); return false; }
  }

  useEffect(() => {
    if (pay?.source === "cash_register") apiFetch<Session[]>("/api/v1/cash/sessions/current").then((s) => {
      setSessions(s); setPay((p) => (p && !p.session && s.length ? { ...p, session: s[0].id } : p));
    }).catch(() => setSessions([]));
  }, [pay?.source]);

  if (!d) return <Modal title={tx("Dépense")} onClose={onClose}>{msg ? <Notice kind="error">{msg.text}</Notice> : <p className="text-sm text-nx-mute">{tx("Chargement…")}</p>}</Modal>;
  if (edit) return <ExpenseForm meta={meta} edit={d} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); load(); onChanged(); }} />;

  const open = d.status === "validated" || d.status === "partial";
  const remainingCur = d.currency === "HTG" ? d.remaining : Math.round((d.remaining / d.exchange_rate) * 100) / 100;

  return (
    <Modal title={`${d.number} · ${d.description}`} onClose={onClose} wide>
      <div className="flex flex-wrap items-center gap-2">
        <Pill cls={STATUS_STYLE[d.status]}>{d.status_label}</Pill>
        <Pill>{d.nature === "fixed" ? tx("Fixe") : tx("Variable")}</Pill>
        {d.recurrence_id && <Pill>{tx("Récurrente")}</Pill>}
        {d.overdue && <Pill cls="border-nx-hot/60 text-nx-hot">{tx("En retard")}</Pill>}
      </div>
      {d.rejection_reason && d.status === "draft" && <div className="mt-3"><Notice kind="warn">{tx("Renvoyée en brouillon :")} {d.rejection_reason}</Notice></div>}
      {d.cancel_reason && <div className="mt-3"><Notice>{tx("Annulée :")} {d.cancel_reason}</Notice></div>}

      <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
        {[
          [tx("Montant"), <>{money(d.amount_currency, d.currency)}{d.currency !== "HTG" && <span className="text-nx-mute"> · {htg(d.amount)} (taux {d.exchange_rate})</span>}</>],
          [tx("Payé"), htg(d.paid_amount)], [tx("Reste à payer"), <b key="r">{htg(d.remaining)}</b>],
          [tx("Catégorie"), `${d.category_label}${d.subcategory_label ? ` › ${d.subcategory_label}` : ""}`],
          [tx("Bénéficiaire"), d.payee ?? "—"], [tx("Site"), d.site ?? tx("Charge commune")],
          [tx("Date"), dfr(d.expense_date)], [tx("Échéance"), dfr(d.due_date)], [tx("Dernier paiement"), dfr(d.payment_date)],
          [tx("Mode prévu"), meta.methods[d.payment_method] ?? d.payment_method], [tx("Financement"), d.funding_source ? meta.sources[d.funding_source] : "—"],
          [tx("Pièce"), d.reference ?? "—"], [tx("Saisie par"), d.created_by ?? "—"], [tx("Approuvée par"), d.approved_by ? `${d.approved_by} · ${dfr(d.approved_at)}` : "—"],
        ].map(([k, v], i) => (
          <div key={i}><dt className="text-xs text-nx-mute">{k}</dt><dd className="tabular-nums">{v}</dd></div>
        ))}
      </dl>
      {d.notes && <p className="mt-3 text-sm text-nx-mute">{d.notes}</p>}

      {msg && <div className="mt-3"><Notice kind={msg.kind}>{msg.text}</Notice></div>}

      <div className="mt-4 flex flex-wrap gap-2">
        {meta.can.write && (d.status === "draft" || d.status === "pending") && <button className={btn} onClick={() => setEdit(true)}>{tx("Modifier")}</button>}
        {meta.can.write && d.status === "draft" && <button className={btnMain} onClick={() => act("/submit", undefined, tx("Dépense soumise."))}>{tx("Soumettre")}</button>}
        {meta.can.approve && d.status === "pending" && <>
          <button className={btnMain} onClick={() => act("/approve", undefined, tx("Dépense validée."))}>{tx("Valider")}</button>
          <button className={btn} onClick={() => setReason({ action: "reject", text: "" })}>{tx("Refuser")}</button>
        </>}
        {meta.can.write && open && <button className={btnMain} onClick={() => setPay({ amount: String(remainingCur), method: d.payment_method === "mobile" ? "moncash" : d.payment_method, source: d.payment_method === "cash" ? "cash_register" : d.payment_method === "bank" || d.payment_method === "check" ? "bank" : "other", paid_on: today(), reference: "", session: "" })}>{tx("Enregistrer un paiement")}</button>}
        {meta.can.write && d.status !== "cancelled" && d.status !== "paid" && d.paid_amount === 0 && <button className={btn} onClick={() => setReason({ action: "cancel", text: "" })}>{tx("Annuler la dépense")}</button>}
      </div>

      {reason && (
        <div className="mt-3 flex flex-wrap items-end gap-2 rounded-lg border border-nx-line p-3">
          <Field label={reason.action === "reject" ? tx("Motif du refus (renvoyée en brouillon)") : tx("Motif de l'annulation")} className="min-w-[260px] flex-1">
            <input className={inputCls} value={reason.text} onChange={(e) => setReason({ ...reason, text: e.target.value })} autoFocus />
          </Field>
          <button className={btnMain} disabled={reason.text.trim().length < 3}
                  onClick={async () => { if (await act(`/${reason.action}`, { reason: reason.text.trim() }, reason.action === "reject" ? tx("Dépense refusée.") : tx("Dépense annulée."))) setReason(null); }}>{tx("Confirmer")}</button>
          <button className={btn} onClick={() => setReason(null)}>{tx("Fermer")}</button>
        </div>
      )}

      {pay && (
        <div className="mt-3 rounded-lg border border-nx-line p-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={tx("Montant ({0})", d.currency)} hint={tx("Reste : {0}", money(remainingCur, d.currency))}>
              <input type="number" className={inputCls} value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} />
            </Field>
            <Field label={tx("Date")}><input type="date" className={inputCls} value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} /></Field>
            <Field label={tx("Mode")}>
              <select className={inputCls} value={pay.method} onChange={(e) => setPay({ ...pay, method: e.target.value, source: e.target.value === "cash" ? pay.source : pay.source === "cash_register" ? "other" : pay.source })}>
                {Object.entries(meta.methods).filter(([k]) => k !== "mobile").map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </Field>
            <Field label={tx("Payé depuis")}>
              <select className={inputCls} value={pay.source} onChange={(e) => setPay({ ...pay, source: e.target.value })}>
                {Object.entries(meta.sources).filter(([k]) => k !== "cash_register" || pay.method === "cash").map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </Field>
            {pay.source === "cash_register" && (
              <Field label={tx("Session de caisse")}>
                <select className={inputCls} value={pay.session} onChange={(e) => setPay({ ...pay, session: e.target.value })}>
                  {!sessions.length && <option value="">{tx("Aucune caisse ouverte")}</option>}
                  {sessions.map((s) => <option key={s.id} value={s.id}>{s.register_name ?? tx("Caisse")} · {s.opened_by_name ?? ""}</option>)}
                </select>
              </Field>
            )}
            <Field label={tx("Référence (n° de chèque, transaction…)")}><input className={inputCls} value={pay.reference} onChange={(e) => setPay({ ...pay, reference: e.target.value })} /></Field>
          </div>
          <p className="mt-2 text-[11px] text-nx-mute">{tx("MonCash et NatCash sont enregistrés comme mode de paiement ; le transfert lui-même se fait dans l'application de l'opérateur.")}</p>
          <div className="mt-3 flex gap-2">
            <button className={btnMain} disabled={!(Number(pay.amount) > 0)} onClick={async () => {
              if (await act("/payments", { amount: Number(pay.amount), currency: d.currency, method: pay.method, source: pay.source, paid_on: pay.paid_on,
                reference: pay.reference || null, cash_session_id: pay.source === "cash_register" ? pay.session || null : null }, tx("Paiement enregistré."))) setPay(null);
            }}>{tx("Enregistrer le paiement")}</button>
            <button className={btn} onClick={() => setPay(null)}>{tx("Fermer")}</button>
          </div>
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <section>
          <h3 className="mb-2 text-sm font-semibold">{tx("Paiements")}</h3>
          {d.payments.length ? (
            <table className="w-full text-sm">
              <tbody className="divide-y divide-nx-line/60">
                {d.payments.map((p) => (
                  <tr key={p.id}>
                    <td className="py-1.5">{dfr(p.paid_on)}<div className="text-xs text-nx-mute">{p.method_label} · {p.source_label}{p.reference ? ` · ${p.reference}` : ""}</div></td>
                    <td className="text-right tabular-nums">{money(p.amount_currency, p.currency)}</td>
                    <td className="w-8 text-right">{meta.can.approve && <button className="text-xs text-nx-mute hover:text-nx-hot" title={tx("Supprimer ce paiement")}
                      onClick={() => act(`/payments/${p.id}`, undefined, tx("Paiement supprimé."))}>✕</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <p className="text-sm text-nx-mute">{tx("Aucun paiement.")}</p>}
        </section>
        <section>
          <h3 className="mb-2 text-sm font-semibold">{tx("Justificatifs")}</h3>
          <ul className="space-y-1 text-sm">
            {d.attachment_list.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-2">
                <button className="truncate text-nx-cyan hover:underline" onClick={() => openAttachment(a.id, a.filename)}>{a.filename}</button>
                <span className="whitespace-nowrap text-xs text-nx-mute">{Math.ceil(a.size / 1024)} {tx("Ko ·")} {dfr(a.uploaded_at)}</span>
              </li>
            ))}
            {!d.attachment_list.length && <li className="text-nx-mute">{tx("Aucun justificatif.")}</li>}
          </ul>
          {meta.can.write && d.status !== "cancelled" && (
            <label className={`${btn} mt-2 inline-block cursor-pointer`}>
              {tx("Joindre un fichier")}
              <input type="file" accept="application/pdf,image/*" className="hidden" onChange={async (e) => {
                const file = e.target.files?.[0]; if (!file) return;
                try { await uploadAttachment(d.id, file); await load(); onChanged(); setMsg({ kind: "ok", text: tx("Justificatif joint.") }); }
                catch (x) { setMsg({ kind: "error", text: err(x) }); }
              }} />
            </label>
          )}
        </section>
      </div>

      <section className="mt-5">
        <h3 className="mb-2 text-sm font-semibold">{tx("Historique")}</h3>
        <ol className="space-y-1 text-xs text-nx-mute">
          {d.history.map((h, i) => (
            <li key={i}><span className="tabular-nums">{new Date(h.at).toLocaleString(locale())}</span> · {h.by ?? tx("Système")} · {ACTION[h.action] ?? h.action}</li>
          ))}
          {!d.history.length && <li>{tx("Aucun événement.")}</li>}
        </ol>
      </section>
    </Modal>
  );
}

const ACTION: Record<string, string> = {
  "expenses.create": tx("Création"), "expenses.update": tx("Modification"), "expenses.submit": tx("Soumission"), "expenses.approve": tx("Validation"),
  "expenses.reject": tx("Refus"), "expenses.cancel": tx("Annulation"), "expenses.pay": tx("Paiement"), "expenses.payment.delete": tx("Suppression d'un paiement"),
  "expenses.attachment.add": tx("Justificatif joint"), "expenses.attachment.delete": tx("Justificatif retiré"), "finance.expense.create": tx("Saisie rapide (Finance)"),
};

/* ------------------------------------------------------------------ liste */

type ListResp = { items: Expense[]; total: number; amount: number; paid: number; page: number; pages: number };

export function ExpenseList({ meta, mode, siteId, reloadKey, onOpen, onNew }: {
  meta: Meta; mode: "all" | "due"; siteId: string; reloadKey: number; onOpen: (id: string) => void; onNew: () => void;
}) {
  const [flt, setFlt] = useState({ q: "", status: "", category: "", payee_id: "", nature: "", from: "", to: "" });
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ListResp | null>(null);
  const [e, setE] = useState<string | null>(null);

  const qs = useMemo(() => {
    const p = new URLSearchParams({ page: String(page), size: "50" });
    Object.entries(flt).forEach(([k, v]) => v && p.set(k, v));
    if (siteId) p.set("warehouse_id", siteId);
    if (mode === "due") p.set("unpaid", "true");
    return p.toString();
  }, [flt, page, siteId, mode]);

  useEffect(() => {
    apiFetch<ListResp>(`/api/v1/expenses?${qs}`).then((r) => { setData(r); setE(null); }).catch((x) => setE(err(x)));
  }, [qs, reloadKey]);

  const set = (k: keyof typeof flt, v: string) => { setFlt((s) => ({ ...s, [k]: v })); setPage(1); };
  const sel = "rounded border border-nx-line bg-nx-bg px-2 py-1.5 text-sm";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input className={`${sel} w-56`} placeholder={tx("Rechercher (n°, description, bénéficiaire)")} value={flt.q} onChange={(x) => set("q", x.target.value)} />
        {mode === "all" && (
          <select className={sel} value={flt.status} onChange={(x) => set("status", x.target.value)} aria-label={tx("Statut")}>
            <option value="">{tx("Tous statuts")}</option>
            {Object.entries(meta.statuses).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            <option value="validated,partial">{tx("Impayées")}</option>
          </select>
        )}
        <select className={sel} value={flt.category} onChange={(x) => set("category", x.target.value)} aria-label={tx("Catégorie")}>
          <option value="">{tx("Toutes catégories")}</option>
          {meta.categories.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
        <select className={sel} value={flt.payee_id} onChange={(x) => set("payee_id", x.target.value)} aria-label={tx("Bénéficiaire")}>
          <option value="">{tx("Tous bénéficiaires")}</option>
          {meta.payees.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select className={sel} value={flt.nature} onChange={(x) => set("nature", x.target.value)} aria-label={tx("Nature")}>
          <option value="">{tx("Fixes et variables")}</option><option value="fixed">{tx("Fixes")}</option><option value="variable">{tx("Variables")}</option>
        </select>
        <input type="date" className={sel} value={flt.from} onChange={(x) => set("from", x.target.value)} aria-label={tx("Du")} />
        <input type="date" className={sel} value={flt.to} onChange={(x) => set("to", x.target.value)} aria-label={tx("Au")} />
        <div className="flex-1" />
        {meta.can.write && <button className={btnMain} onClick={onNew}>{tx("+ Nouvelle dépense")}</button>}
      </div>
      {e && <Notice kind="error">{e}</Notice>}
      {data && (
        <>
          <div className="flex flex-wrap gap-4 text-sm text-nx-mute">
            <span>{data.total} {tx("dépense(s)")}</span>
            <span>{tx("Montant :")} <b className="text-nx-ink tabular-nums">{htg(data.amount)}</b></span>
            <span>{tx("Payé :")} <b className="text-nx-ink tabular-nums">{htg(data.paid)}</b></span>
            <span>{tx("Reste :")} <b className="text-nx-ink tabular-nums">{htg(data.amount - data.paid)}</b></span>
          </div>
          <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-nx-mute">
                <tr className="border-b border-nx-line">
                  <th className="px-3 py-2">N°</th><th className="px-3 py-2">{mode === "due" ? tx("Échéance") : tx("Date")}</th>
                  <th className="px-3 py-2">{tx("Description")}</th><th className="px-3 py-2">{tx("Catégorie")}</th><th className="px-3 py-2">{tx("Bénéficiaire")}</th>
                  <th className="px-3 py-2 text-right">{tx("Montant")}</th><th className="px-3 py-2 text-right">{tx("Reste")}</th><th className="px-3 py-2">{tx("Statut")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-nx-line/60">
                {data.items.map((x) => (
                  <tr key={x.id} className="cursor-pointer hover:bg-nx-cyan/5" onClick={() => onOpen(x.id)}>
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">{x.number}</td>
                    <td className={`whitespace-nowrap px-3 py-2 ${mode === "due" && x.overdue ? "text-nx-hot" : ""}`}>{dfr(mode === "due" ? x.due_date : x.expense_date)}</td>
                    <td className="px-3 py-2">{x.description}{x.attachments > 0 && <span className="ml-1 text-xs text-nx-mute" title={tx("Justificatif joint")}>📎</span>}{x.recurrence_id && <span className="ml-1 text-xs text-nx-mute" title={tx("Récurrente")}>↻</span>}</td>
                    <td className="px-3 py-2">{x.category_label}{x.subcategory_label && <div className="text-xs text-nx-mute">{x.subcategory_label}</div>}</td>
                    <td className="px-3 py-2">{x.payee ?? "—"}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{money(x.amount_currency, x.currency)}{x.currency !== "HTG" && <div className="text-xs text-nx-mute">{htg(x.amount)}</div>}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{x.remaining > 0 && x.status !== "cancelled" ? htg(x.remaining) : "—"}</td>
                    <td className="px-3 py-2"><Pill cls={STATUS_STYLE[x.status]}>{x.status_label}</Pill>{x.overdue && <Pill cls="ml-1 border-nx-hot/60 text-nx-hot">{tx("En retard")}</Pill>}</td>
                  </tr>
                ))}
                {!data.items.length && <tr><td colSpan={8} className="px-3 py-6 text-center text-nx-mute">{tx("Aucune dépense.")}</td></tr>}
              </tbody>
            </table>
          </div>
          {data.pages > 1 && (
            <div className="flex items-center gap-2 text-sm">
              <button className={btn} disabled={page <= 1} onClick={() => setPage(page - 1)}>{tx("Précédent")}</button>
              <span className="text-nx-mute">{tx("Page")} {page} / {data.pages}</span>
              <button className={btn} disabled={page >= data.pages} onClick={() => setPage(page + 1)}>{tx("Suivant")}</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
