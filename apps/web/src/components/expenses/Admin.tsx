"use client";
/* Budgets annuels, dépenses récurrentes, bénéficiaires et réglages (seuils, catégories). */
import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { Notice, Pill, btn, btnMain } from "@/components/intel/ui";
import { Field, MONTHS, Meta, Modal, dfr, htg, inputCls, money, pct, today } from "./common";

const err = (e: unknown) => (e instanceof Error ? e.message : "Erreur");
type Msg = { kind: "ok" | "error"; text: string } | null;

/* ------------------------------------------------------------------ budgets */

type BudgetResp = { year: number; items: { category: string; month: number; amount: number }[]; actual: { category: string; month: number; amount: number }[] };

export function Budgets({ meta, siteId }: { meta: Meta; siteId: string }) {
  const [year, setYear] = useState(new Date().getFullYear());
  const [grid, setGrid] = useState<Record<string, number[]>>({});
  const [actual, setActual] = useState<Record<string, number[]>>({});
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [copyPct, setCopyPct] = useState("5");
  const cats = meta.categories.filter((c) => c.is_active);
  const ws = siteId ? `&warehouse_id=${siteId}` : "";

  async function load() {
    try {
      const r = await apiFetch<BudgetResp>(`/api/v1/expenses/budgets?year=${year}${ws}`);
      const g: Record<string, number[]> = {}, a: Record<string, number[]> = {};
      cats.forEach((c) => { g[c.code] = Array(12).fill(0); a[c.code] = Array(12).fill(0); });
      r.items.forEach((i) => { (g[i.category] ??= Array(12).fill(0))[i.month - 1] = i.amount; });
      r.actual.forEach((i) => { (a[i.category] ??= Array(12).fill(0))[i.month - 1] = i.amount; });
      setGrid(g); setActual(a); setDirty(false);
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [year, siteId]);

  const cell = (c: string, m: number, v: string) => { setGrid((g) => ({ ...g, [c]: g[c].map((x, i) => (i === m ? Number(v) || 0 : x)) })); setDirty(true); };
  const fill = (c: string) => { setGrid((g) => ({ ...g, [c]: Array(12).fill(g[c][0]) })); setDirty(true); };
  const sum = (a: number[] = []) => a.reduce((s, x) => s + x, 0);
  const colTotal = (m: number) => cats.reduce((s, c) => s + (grid[c.code]?.[m] ?? 0), 0);
  const colActual = (m: number) => Object.values(actual).reduce((s, a) => s + (a[m] ?? 0), 0);

  async function save() {
    setMsg(null);
    const items = Object.entries(grid).flatMap(([category, arr]) => arr.map((amount, i) => ({ category, month: i + 1, amount })));
    try {
      await apiFetch("/api/v1/expenses/budgets", { method: "PUT", body: JSON.stringify({ year, warehouse_id: siteId || null, items }) });
      setMsg({ kind: "ok", text: "Budget enregistré." }); setDirty(false);
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }
  async function copy() {
    setMsg(null);
    try {
      await apiFetch("/api/v1/expenses/budgets/copy", { method: "POST", body: JSON.stringify({ from_year: year - 1, to_year: year, change_pct: Number(copyPct) || 0, warehouse_id: siteId || null }) });
      await load(); setMsg({ kind: "ok", text: `Budget ${year} préparé à partir de ${year - 1} (${copyPct} %). Vérifiez puis enregistrez si vous modifiez.` });
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }

  const total = cats.reduce((s, c) => s + sum(grid[c.code]), 0);
  const totalActual = Object.values(actual).reduce((s, a) => s + sum(a), 0);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button className={btn} onClick={() => setYear(year - 1)}>‹</button>
        <span className="text-lg font-semibold tabular-nums">{year}</span>
        <button className={btn} onClick={() => setYear(year + 1)}>›</button>
        <span className="ml-3 text-sm text-nx-mute">Budget annuel : <b className="text-nx-ink">{htg(total)}</b> · Réalisé : <b className="text-nx-ink">{htg(totalActual)}</b>{total > 0 && ` (${pct((totalActual / total) * 100)})`}</span>
        <div className="flex-1" />
        {meta.can.manage && <>
          <span className="text-sm text-nx-mute">Reprendre {year - 1}</span>
          <input type="number" className={`${inputCls} !w-20`} value={copyPct} onChange={(e) => setCopyPct(e.target.value)} aria-label="Variation en %" />
          <span className="text-sm text-nx-mute">%</span>
          <button className={btn} onClick={copy}>Copier</button>
          <button className={btnMain} disabled={!dirty} onClick={save}>Enregistrer</button>
        </>}
      </div>
      <p className="text-xs text-nx-mute">{siteId ? "Budget propre au site choisi." : "Budget global (toutes pharmacies et dépôts)."} Sous chaque montant : le réalisé du mois. Si aucun budget n'existe pour l'année précédente, la copie part des dépenses réelles.</p>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-xs">
          <thead className="text-nx-mute">
            <tr className="border-b border-nx-line">
              <th className="sticky left-0 bg-nx-panel px-2 py-2 text-left">Catégorie</th>
              {MONTHS.map((m) => <th key={m} className="px-1 py-2 text-right">{m}</th>)}
              <th className="whitespace-nowrap px-2 py-2 text-right">Année (HTG)</th><th className="whitespace-nowrap px-2 py-2 text-right">Réalisé</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-nx-line/50">
            {cats.map((c) => {
              const b = grid[c.code] ?? Array(12).fill(0), a = actual[c.code] ?? Array(12).fill(0);
              const over = sum(b) > 0 && sum(a) > sum(b);
              return (
                <tr key={c.code}>
                  <td className="sticky left-0 bg-nx-panel px-2 py-1 text-sm">
                    {c.name}
                    {meta.can.manage && <button className="ml-1 text-[10px] text-nx-cyan hover:underline" title="Recopier janvier sur les 12 mois" onClick={() => fill(c.code)}>→12</button>}
                  </td>
                  {b.map((v, m) => (
                    <td key={m} className="px-0.5 py-1 text-right">
                      <input type="number" min="0" disabled={!meta.can.manage} value={v || ""} onChange={(e) => cell(c.code, m, e.target.value)}
                             className={`w-[64px] rounded border bg-nx-bg px-1 py-0.5 text-right tabular-nums outline-none focus:border-nx-cyan ${a[m] > v && v > 0 ? "border-nx-hot/60" : "border-nx-line"}`} />
                      <div className={`pr-1 tabular-nums ${a[m] > v && v > 0 ? "text-nx-hot" : "text-nx-mute"}`}>{a[m] ? Math.round(a[m]).toLocaleString("fr-FR") : ""}</div>
                    </td>
                  ))}
                  <td className="whitespace-nowrap px-2 text-right tabular-nums">{Math.round(sum(b)).toLocaleString("fr-FR")}</td>
                  <td className={`whitespace-nowrap px-2 text-right tabular-nums ${over ? "text-nx-hot" : ""}`}>{Math.round(sum(a)).toLocaleString("fr-FR")}</td>
                </tr>
              );
            })}
            <tr className="font-semibold">
              <td className="sticky left-0 bg-nx-panel px-2 py-2 text-sm">Total</td>
              {MONTHS.map((_, m) => (
                <td key={m} className="px-1 py-2 text-right tabular-nums">
                  {Math.round(colTotal(m)).toLocaleString("fr-FR")}
                  <div className={`font-normal ${colActual(m) > colTotal(m) && colTotal(m) > 0 ? "text-nx-hot" : "text-nx-mute"}`}>{colActual(m) ? Math.round(colActual(m)).toLocaleString("fr-FR") : ""}</div>
                </td>
              ))}
              <td className="whitespace-nowrap px-2 text-right tabular-nums">{Math.round(total).toLocaleString("fr-FR")}</td><td className="whitespace-nowrap px-2 text-right tabular-nums">{Math.round(totalActual).toLocaleString("fr-FR")}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ récurrentes */

type Rec = {
  id: string; description: string; category: string; category_label: string; subcategory_id: string | null; payee_id: string | null; payee: string | null;
  warehouse_id: string | null; site: string | null; amount: number; currency: string; nature: string; payment_method: string; frequency: string;
  frequency_label: string; start_date: string; end_date: string | null; next_date: string; due_days: number; auto_validate: boolean; is_active: boolean; monthly_cost: number;
};

export function Recurrences({ meta, onChanged }: { meta: Meta; onChanged: () => void }) {
  const [rows, setRows] = useState<Rec[]>([]);
  const [edit, setEdit] = useState<Partial<Rec> | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const load = () => apiFetch<Rec[]>("/api/v1/expenses/recurrences").then(setRows).catch((e) => setMsg({ kind: "error", text: err(e) }));
  useEffect(() => { load(); }, []);

  async function save() {
    if (!edit) return;
    const body = {
      description: edit.description, category: edit.category, subcategory_id: edit.subcategory_id || null, payee_id: edit.payee_id || null,
      warehouse_id: edit.warehouse_id || null, amount: Number(edit.amount), currency: edit.currency ?? "HTG", nature: edit.nature ?? "fixed",
      payment_method: edit.payment_method ?? "bank", frequency: edit.frequency ?? "monthly", start_date: edit.start_date, end_date: edit.end_date || null,
      due_days: Number(edit.due_days ?? 0), auto_validate: edit.auto_validate ?? true, is_active: edit.is_active ?? true,
    };
    try {
      const r = await apiFetch<{ generated?: number }>(`/api/v1/expenses/recurrences${edit.id ? `/${edit.id}` : ""}`, { method: edit.id ? "PATCH" : "POST", body: JSON.stringify(body) });
      setMsg({ kind: "ok", text: edit.id ? "Récurrence mise à jour." : `Récurrence créée${r?.generated ? `, ${r.generated} dépense(s) générée(s)` : ""}.` });
      setEdit(null); load(); onChanged();
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }

  const monthly = rows.filter((r) => r.is_active).reduce((s, r) => s + r.monthly_cost, 0);
  const cat = meta.categories.find((c) => c.code === edit?.category);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm text-nx-mute">Coût mensuel des dépenses récurrentes actives : <b className="text-nx-ink">{htg(monthly)}</b></span>
        <div className="flex-1" />
        {meta.can.manage && <button className={btnMain} onClick={() => setEdit({ category: meta.categories[0]?.code, currency: "HTG", nature: "fixed", payment_method: "bank", frequency: "monthly", start_date: today(), due_days: 0, auto_validate: true, is_active: true })}>+ Nouvelle récurrence</button>}
      </div>
      <p className="text-xs text-nx-mute">Chaque occurrence due devient une dépense (validée si « validation automatique », sinon soumise). Rien n'est payé automatiquement.</p>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-nx-mute"><tr className="border-b border-nx-line">
            <th className="px-3 py-2">Description</th><th className="px-3 py-2">Catégorie</th><th className="px-3 py-2">Bénéficiaire</th><th className="px-3 py-2">Fréquence</th>
            <th className="px-3 py-2 text-right">Montant</th><th className="px-3 py-2">Prochaine</th><th className="px-3 py-2">État</th></tr></thead>
          <tbody className="divide-y divide-nx-line/60">
            {rows.map((r) => (
              <tr key={r.id} className={meta.can.manage ? "cursor-pointer hover:bg-nx-cyan/5" : ""} onClick={() => meta.can.manage && setEdit(r)}>
                <td className="px-3 py-2">{r.description}<div className="text-xs text-nx-mute">{r.site ?? "Charge commune"}</div></td>
                <td className="px-3 py-2">{r.category_label}</td><td className="px-3 py-2">{r.payee ?? "—"}</td><td className="px-3 py-2">{r.frequency_label}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{money(r.amount, r.currency)}</td>
                <td className="px-3 py-2">{dfr(r.next_date)}</td>
                <td className="px-3 py-2">{r.is_active ? <Pill cls="border-nx-ok/50 text-nx-ok">Active</Pill> : <Pill>Arrêtée</Pill>}</td>
              </tr>
            ))}
            {!rows.length && <tr><td colSpan={7} className="px-3 py-6 text-center text-nx-mute">Aucune dépense récurrente.</td></tr>}
          </tbody>
        </table>
      </div>
      {edit && (
        <Modal title={edit.id ? "Modifier la récurrence" : "Nouvelle dépense récurrente"} onClose={() => setEdit(null)} wide>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Description" className="sm:col-span-2"><input className={inputCls} value={edit.description ?? ""} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></Field>
            <Field label="Fréquence"><select className={inputCls} value={edit.frequency} onChange={(e) => setEdit({ ...edit, frequency: e.target.value })}>
              {Object.entries(meta.frequencies).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="Catégorie"><select className={inputCls} value={edit.category} onChange={(e) => setEdit({ ...edit, category: e.target.value, subcategory_id: null })}>
              {meta.categories.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}</select></Field>
            <Field label="Sous-catégorie"><select className={inputCls} value={edit.subcategory_id ?? ""} onChange={(e) => setEdit({ ...edit, subcategory_id: e.target.value || null })}>
              <option value="">—</option>{cat?.subcategories.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
            <Field label="Nature"><select className={inputCls} value={edit.nature} onChange={(e) => setEdit({ ...edit, nature: e.target.value })}>
              <option value="fixed">Fixe</option><option value="variable">Variable</option></select></Field>
            <Field label="Montant"><input type="number" className={inputCls} value={edit.amount ?? ""} onChange={(e) => setEdit({ ...edit, amount: Number(e.target.value) })} /></Field>
            <Field label="Devise" hint="USD converti au taux du jour de chaque occurrence"><select className={inputCls} value={edit.currency} onChange={(e) => setEdit({ ...edit, currency: e.target.value })}>
              <option>HTG</option><option>USD</option></select></Field>
            <Field label="Mode de paiement"><select className={inputCls} value={edit.payment_method} onChange={(e) => setEdit({ ...edit, payment_method: e.target.value })}>
              {Object.entries(meta.methods).filter(([k]) => k !== "mobile").map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="Bénéficiaire"><select className={inputCls} value={edit.payee_id ?? ""} onChange={(e) => setEdit({ ...edit, payee_id: e.target.value || null })}>
              <option value="">—</option>{meta.payees.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
            <Field label="Site"><select className={inputCls} value={edit.warehouse_id ?? ""} onChange={(e) => setEdit({ ...edit, warehouse_id: e.target.value || null })}>
              <option value="">Charge commune</option>{meta.sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Field>
            <Field label="Délai de paiement (jours)"><input type="number" min="0" max="90" className={inputCls} value={edit.due_days ?? 0} onChange={(e) => setEdit({ ...edit, due_days: Number(e.target.value) })} /></Field>
            <Field label="Début"><input type="date" className={inputCls} value={edit.start_date ?? ""} onChange={(e) => setEdit({ ...edit, start_date: e.target.value })} /></Field>
            <Field label="Fin (facultatif)"><input type="date" className={inputCls} value={edit.end_date ?? ""} onChange={(e) => setEdit({ ...edit, end_date: e.target.value || null })} /></Field>
            <div className="space-y-1 pt-5 text-sm">
              <label className="flex items-center gap-2"><input type="checkbox" checked={edit.auto_validate ?? true} onChange={(e) => setEdit({ ...edit, auto_validate: e.target.checked })} />Validation automatique</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={edit.is_active ?? true} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} />Active</label>
            </div>
          </div>
          {msg?.kind === "error" && <div className="mt-3"><Notice kind="error">{msg.text}</Notice></div>}
          <div className="mt-4 flex justify-end gap-2">
            <button className={btn} onClick={() => setEdit(null)}>Annuler</button>
            <button className={btnMain} disabled={!edit.description || !(Number(edit.amount) > 0) || !edit.start_date} onClick={save}>Enregistrer</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ bénéficiaires */

type Payee = { id: string; name: string; kind: string; phone: string | null; email: string | null; tax_id: string | null; notes: string | null;
               is_active: boolean; supplier_id: string | null; total: number; count: number; last: string | null };
const KINDS: Record<string, string> = { company: "Entreprise", person: "Particulier", employee: "Personnel", administration: "Administration", supplier: "Fournisseur" };

export function Payees({ meta, onChanged }: { meta: Meta; onChanged: () => void }) {
  const [rows, setRows] = useState<Payee[]>([]);
  const [edit, setEdit] = useState<Partial<Payee> | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [q, setQ] = useState("");
  const load = () => apiFetch<Payee[]>("/api/v1/expenses/payees").then(setRows).catch((e) => setMsg({ kind: "error", text: err(e) }));
  useEffect(() => { load(); }, []);
  const shown = useMemo(() => rows.filter((r) => r.name.toLowerCase().includes(q.toLowerCase())), [rows, q]);

  async function save() {
    if (!edit) return;
    const body = { name: edit.name, kind: edit.kind ?? "company", phone: edit.phone || null, email: edit.email || null, tax_id: edit.tax_id || null,
                   notes: edit.notes || null, is_active: edit.is_active ?? true, supplier_id: edit.supplier_id ?? null };
    try {
      await apiFetch(`/api/v1/expenses/payees${edit.id ? `/${edit.id}` : ""}`, { method: edit.id ? "PATCH" : "POST", body: JSON.stringify(body) });
      setEdit(null); setMsg({ kind: "ok", text: "Bénéficiaire enregistré." }); load(); onChanged();
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input className={`${inputCls} !w-64`} placeholder="Rechercher" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="flex-1" />
        {meta.can.write && <button className={btnMain} onClick={() => setEdit({ kind: "company", is_active: true })}>+ Nouveau bénéficiaire</button>}
      </div>
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      <div className="overflow-x-auto rounded-xl border border-nx-line bg-nx-panel">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-nx-mute"><tr className="border-b border-nx-line">
            <th className="px-3 py-2">Nom</th><th className="px-3 py-2">Type</th><th className="px-3 py-2">Contact</th>
            <th className="px-3 py-2 text-right">Dépenses</th><th className="px-3 py-2 text-right">Total (12 mois)</th><th className="px-3 py-2">Dernière</th></tr></thead>
          <tbody className="divide-y divide-nx-line/60">
            {shown.map((p) => (
              <tr key={p.id} className={meta.can.write ? "cursor-pointer hover:bg-nx-cyan/5" : ""} onClick={() => meta.can.write && setEdit(p)}>
                <td className="px-3 py-2">{p.name}{!p.is_active && <Pill cls="ml-2 border-nx-line text-nx-mute">Inactif</Pill>}</td>
                <td className="px-3 py-2">{KINDS[p.kind] ?? p.kind}</td>
                <td className="px-3 py-2 text-xs text-nx-mute">{[p.phone, p.email].filter(Boolean).join(" · ") || "—"}</td>
                <td className="px-3 py-2 text-right tabular-nums">{p.count}</td>
                <td className="px-3 py-2 text-right tabular-nums">{htg(p.total)}</td>
                <td className="px-3 py-2">{dfr(p.last)}</td>
              </tr>
            ))}
            {!shown.length && <tr><td colSpan={6} className="px-3 py-6 text-center text-nx-mute">Aucun bénéficiaire.</td></tr>}
          </tbody>
        </table>
      </div>
      {edit && (
        <Modal title={edit.id ? "Modifier le bénéficiaire" : "Nouveau bénéficiaire"} onClose={() => setEdit(null)}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Nom" className="sm:col-span-2"><input className={inputCls} value={edit.name ?? ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Type"><select className={inputCls} value={edit.kind} onChange={(e) => setEdit({ ...edit, kind: e.target.value })}>
              {Object.entries(KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="NIF"><input className={inputCls} value={edit.tax_id ?? ""} onChange={(e) => setEdit({ ...edit, tax_id: e.target.value })} /></Field>
            <Field label="Téléphone"><input className={inputCls} value={edit.phone ?? ""} onChange={(e) => setEdit({ ...edit, phone: e.target.value })} /></Field>
            <Field label="Courriel"><input className={inputCls} value={edit.email ?? ""} onChange={(e) => setEdit({ ...edit, email: e.target.value })} /></Field>
            <Field label="Notes" className="sm:col-span-2"><textarea rows={2} className={inputCls} value={edit.notes ?? ""} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={edit.is_active ?? true} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} />Actif</label>
          </div>
          <div className="mt-4 flex justify-end gap-2">
            <button className={btn} onClick={() => setEdit(null)}>Annuler</button>
            <button className={btnMain} disabled={(edit.name ?? "").trim().length < 2} onClick={save}>Enregistrer</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ réglages */

export function Settings({ meta, onChanged }: { meta: Meta; onChanged: () => void }) {
  const s = meta.settings;
  const [f, setF] = useState({ approval_threshold: s.approval_threshold?.toString() ?? "", self_approval: s.self_approval,
                               budget_alert_pct: String(s.budget_alert_pct), receipt_required_above: s.receipt_required_above?.toString() ?? "" });
  const [msg, setMsg] = useState<Msg>(null);
  const [newCat, setNewCat] = useState<{ name: string; parent_id: string; nature: string }>({ name: "", parent_id: "", nature: "variable" });
  const [cats, setCats] = useState(meta.categories);
  const reloadCats = () => apiFetch<Meta["categories"]>("/api/v1/expenses/categories?all=true").then(setCats).catch(() => undefined);
  useEffect(() => { reloadCats(); }, []);

  async function saveSettings() {
    try {
      await apiFetch("/api/v1/expenses/settings", { method: "PUT", body: JSON.stringify({
        approval_threshold: f.approval_threshold ? Number(f.approval_threshold) : null, self_approval: f.self_approval,
        budget_alert_pct: Number(f.budget_alert_pct) || 90, receipt_required_above: f.receipt_required_above ? Number(f.receipt_required_above) : null }) });
      setMsg({ kind: "ok", text: "Réglages enregistrés." }); onChanged();
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }
  async function patchCat(id: string, body: Record<string, unknown>) {
    try { await apiFetch(`/api/v1/expenses/categories/${id}`, { method: "PATCH", body: JSON.stringify(body) }); await reloadCats(); onChanged(); }
    catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }
  async function addCat() {
    try {
      await apiFetch("/api/v1/expenses/categories", { method: "POST", body: JSON.stringify({ name: newCat.name.trim(), parent_id: newCat.parent_id || null, nature: newCat.nature }) });
      setNewCat({ ...newCat, name: "" }); await reloadCats(); onChanged(); setMsg({ kind: "ok", text: "Catégorie ajoutée." });
    } catch (e) { setMsg({ kind: "error", text: err(e) }); }
  }
  const dis = !meta.can.manage;

  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <section className="space-y-3 rounded-xl border border-nx-line bg-nx-panel p-4">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-nx-mute">Validation et contrôles</h2>
        <Field label="Seuil de validation (HTG)" hint="À partir de ce montant, la dépense attend la validation d'un responsable. Vide = pas de validation.">
          <input type="number" disabled={dis} className={inputCls} value={f.approval_threshold} onChange={(e) => setF({ ...f, approval_threshold: e.target.value })} />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" disabled={dis} checked={f.self_approval} onChange={(e) => setF({ ...f, self_approval: e.target.checked })} />
          Un approbateur peut valider ses propres dépenses
        </label>
        <Field label="Alerte de budget (%)" hint="Alerte quand une catégorie atteint ce pourcentage de son budget du mois.">
          <input type="number" min="50" max="100" disabled={dis} className={inputCls} value={f.budget_alert_pct} onChange={(e) => setF({ ...f, budget_alert_pct: e.target.value })} />
        </Field>
        <Field label="Justificatif exigé au-dessus de (HTG)" hint="Les dépenses sans pièce au-delà de ce montant sont signalées.">
          <input type="number" disabled={dis} className={inputCls} value={f.receipt_required_above} onChange={(e) => setF({ ...f, receipt_required_above: e.target.value })} />
        </Field>
        {meta.can.manage && <button className={btnMain} onClick={saveSettings}>Enregistrer</button>}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      </section>

      <section className="rounded-xl border border-nx-line bg-nx-panel p-4">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-nx-mute">Catégories et sous-catégories</h2>
        {meta.can.manage && (
          <div className="mb-4 flex flex-wrap items-end gap-2">
            <Field label="Nom" className="min-w-[180px] flex-1"><input className={inputCls} value={newCat.name} onChange={(e) => setNewCat({ ...newCat, name: e.target.value })} /></Field>
            <Field label="Dans"><select className={inputCls} value={newCat.parent_id} onChange={(e) => setNewCat({ ...newCat, parent_id: e.target.value })}>
              <option value="">Nouvelle catégorie</option>{cats.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
            <Field label="Nature"><select className={inputCls} value={newCat.nature} onChange={(e) => setNewCat({ ...newCat, nature: e.target.value })}>
              <option value="fixed">Fixe</option><option value="variable">Variable</option></select></Field>
            <button className={btnMain} disabled={newCat.name.trim().length < 2} onClick={addCat}>Ajouter</button>
          </div>
        )}
        <ul className="divide-y divide-nx-line/60 text-sm">
          {cats.map((c) => (
            <li key={c.id} className="py-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className={`font-medium ${c.is_active ? "" : "text-nx-mute line-through"}`}>{c.name}</span>
                <Pill>{c.nature === "fixed" ? "Fixe" : "Variable"}</Pill>
                {!c.is_system && <Pill cls="border-nx-cyan/40 text-nx-cyan">Ajoutée</Pill>}
                <div className="flex-1" />
                {meta.can.manage && <>
                  <button className="text-xs text-nx-mute hover:text-nx-cyan" onClick={() => patchCat(c.id, { nature: c.nature === "fixed" ? "variable" : "fixed" })}>Changer la nature</button>
                  <button className="text-xs text-nx-mute hover:text-nx-cyan" onClick={() => patchCat(c.id, { is_active: !c.is_active })}>{c.is_active ? "Masquer" : "Réactiver"}</button>
                </>}
              </div>
              {c.subcategories.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-1">
                  {c.subcategories.map((s) => (
                    <button key={s.id} disabled={dis} title={dis ? undefined : s.is_active ? "Cliquer pour masquer" : "Cliquer pour réactiver"}
                            onClick={() => patchCat(s.id, { is_active: !s.is_active })}
                            className={`rounded border px-1.5 py-0.5 text-[11px] ${s.is_active ? "border-nx-line text-nx-ink/80" : "border-nx-line/50 text-nx-mute line-through"}`}>{s.name}</button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-nx-mute">Les catégories ne se suppriment pas : masquez-les pour garder l'historique intact.</p>
      </section>
    </div>
  );
}
