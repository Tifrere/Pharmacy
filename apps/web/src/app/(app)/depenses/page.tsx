"use client";
import { tx } from "@/lib/i18n";
import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import { Header, Notice, Page, Tabs, btn, btnMain } from "@/components/intel/ui";
import { Meta, MONTHS } from "@/components/expenses/common";
import Dashboard, { Dash } from "@/components/expenses/Dashboard";
import { ExpenseDetail, ExpenseForm, ExpenseList } from "@/components/expenses/Expenses";
import { Budgets, Payees, Recurrences, Settings } from "@/components/expenses/Admin";

/* Dépenses & charges d'exploitation : module autonome (saisie, validation, paiements, budgets, prévisions, rapports). */

type Tab = "dashboard" | "list" | "due" | "budgets" | "recurring" | "payees" | "settings";
const TABS: [Tab, string][] = [
  ["dashboard", tx("Tableau de bord")], ["list", tx("Dépenses")], ["due", tx("Échéances")], ["budgets", tx("Budgets")],
  ["recurring", tx("Récurrentes")], ["payees", tx("Bénéficiaires")], ["settings", tx("Réglages")],
];

function DepensesInner() {
  const router = useRouter();
  const sp = useSearchParams();
  const tab = (sp.get("tab") as Tab) || "dashboard";
  const openId = sp.get("id");
  const now = new Date();
  const [ym, setYm] = useState<[number, number]>([now.getFullYear(), now.getMonth() + 1]);
  const [site, setSite] = useState("");
  const [meta, setMeta] = useState<Meta | null>(null);
  const [dash, setDash] = useState<Dash | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const go = useCallback((t: Tab, id?: string | null) => {
    const p = new URLSearchParams();
    if (t !== "dashboard") p.set("tab", t);
    if (id) p.set("id", id);
    router.replace(`/depenses${p.toString() ? `?${p}` : ""}`, { scroll: false });
  }, [router]);

  const loadMeta = useCallback(() => apiFetch<Meta>("/api/v1/expenses/meta").then(setMeta).catch((e) => setErr(e?.message ?? tx("Erreur"))), []);
  useEffect(() => { loadMeta(); }, [loadMeta]);

  useEffect(() => {
    if (tab !== "dashboard") return;
    const w = site ? `&warehouse_id=${site}` : "";
    apiFetch<Dash>(`/api/v1/expenses/dashboard?year=${ym[0]}&month=${ym[1]}${w}`).then((d) => { setDash(d); setErr(null); })
      .catch((e) => setErr(e?.message ?? tx("Erreur")));
  }, [tab, ym, site, reloadKey]);

  const changed = () => setReloadKey((k) => k + 1);
  const shift = (n: number) => setYm(([y, m]) => { const d = new Date(y, m - 1 + n, 1); return [d.getFullYear(), d.getMonth() + 1]; });

  return (
    <AppShell>
      <Page>
        <Header section={tx("Caisse & finance")} title={tx("Dépenses & charges")}
                sub={tx("Charges d'exploitation de la pharmacie : saisie, validation, paiements, budgets et rentabilité. Les achats de stock n'en font pas partie.")}
                right={<>
                  {meta && meta.sites.length > 1 && (
                    <select className="rounded border border-nx-line bg-nx-bg px-2 py-1.5 text-sm" value={site} onChange={(e) => setSite(e.target.value)} aria-label={tx("Site")}>
                      <option value="">{tx("Tous les sites")}</option>
                      {meta.sites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                    </select>
                  )}
                  <Link href="/reports?category=expenses" className={btn}>{tx("Rapports")}</Link>
                  {meta?.can.write && <button className={btnMain} onClick={() => setCreating(true)}>{tx("+ Nouvelle dépense")}</button>}
                </>} />
        <Tabs label={tx("Sections")} value={tab} options={TABS} onChange={(t) => go(t)} />
        {err && <Notice kind="error">{err}</Notice>}

        {tab === "dashboard" && (
          <>
            <div className="flex items-center gap-2">
              <button className={btn} onClick={() => shift(-1)} aria-label={tx("Mois précédent")}>‹</button>
              <span className="min-w-[140px] text-center text-lg font-semibold">{MONTHS[ym[1] - 1]} {ym[0]}</span>
              <button className={btn} onClick={() => shift(1)} aria-label={tx("Mois suivant")}>›</button>
            </div>
            {dash && meta ? <Dashboard d={dash} alertPct={meta.settings.budget_alert_pct} onOpen={(id) => go(tab, id)} onTab={(t) => go(t as Tab)} />
              : !err && <p className="text-sm text-nx-mute">{tx("Chargement…")}</p>}
          </>
        )}
        {meta && (tab === "list" || tab === "due") && (
          <ExpenseList key={tab} meta={meta} mode={tab === "due" ? "due" : "all"} siteId={site} reloadKey={reloadKey}
                       onOpen={(id) => go(tab, id)} onNew={() => setCreating(true)} />
        )}
        {meta && tab === "budgets" && <Budgets meta={meta} siteId={site} />}
        {meta && tab === "recurring" && <Recurrences meta={meta} onChanged={changed} />}
        {meta && tab === "payees" && <Payees meta={meta} onChanged={() => { loadMeta(); changed(); }} />}
        {meta && tab === "settings" && <Settings meta={meta} onChanged={() => { loadMeta(); changed(); }} />}

        {meta && creating && (
          <ExpenseForm meta={meta} onClose={() => setCreating(false)}
                       onSaved={(id) => { setCreating(false); changed(); if (id) go(tab === "dashboard" ? "list" : tab, id); else if (tab === "dashboard") changed(); }} />
        )}
        {meta && openId && <ExpenseDetail key={openId} id={openId} meta={meta} onClose={() => go(tab)} onChanged={changed} />}
      </Page>
    </AppShell>
  );
}

export default function DepensesPage() {
  return <Suspense fallback={null}><DepensesInner /></Suspense>;
}
