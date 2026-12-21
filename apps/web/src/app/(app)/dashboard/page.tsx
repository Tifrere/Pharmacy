"use client";
import { getLang, setLang as setUiLang, tx } from "@/lib/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import DashboardView from "@/components/dashboard/DashboardView";
import { apiFetch } from "@/lib/api";
import { DICT } from "@/lib/dashboard/i18n";
import type { Currency, Lang, Overview } from "@/lib/dashboard/types";

const REFRESH_MS = 60_000;

function usePref<T extends string>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(initial);
  useEffect(() => {
    const saved = localStorage.getItem(key);
    if (saved) setV(saved as T);
  }, [key]);
  const set = useCallback(
    (nv: T) => {
      setV(nv);
      localStorage.setItem(key, nv);
    },
    [key],
  );
  return [v, set];
}

export default function DashboardPage() {
  const lang: Lang = getLang();
  const setLang = (l: Lang) => setUiLang(l);
  const [currency, setCurrency] = usePref<Currency>("nx.currency", "HTG");
  const [daysPref, setDaysPref] = usePref<string>("nx.dashboard.days", "30");
  const [warehouseId, setWarehouseId] = useState<string | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const reqId = useRef(0);
  const days = Number(daysPref) || 30;

  const load = useCallback(async () => {
    const id = ++reqId.current;
    setRefreshing(true);
    try {
      const q = new URLSearchParams({ days: String(days) });
      if (warehouseId) q.set("warehouse_id", warehouseId);
      const o = await apiFetch<Overview>(`/api/v1/dashboard/overview?${q}`);
      if (id === reqId.current) {
        setData(o);
        setErr(null);
      }
    } catch (e: any) {
      if (id === reqId.current) setErr(e?.message ?? tx("Erreur"));
    } finally {
      if (id === reqId.current) setRefreshing(false);
    }
  }, [days, warehouseId]);

  useEffect(() => {
    load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, REFRESH_MS);
    const onVisible = () => document.visibilityState === "visible" && load();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  const saveRate = useCallback(
    async (htg_per_usd: number) => {
      await apiFetch("/api/v1/dashboard/exchange-rate", {
        method: "PUT",
        body: JSON.stringify({ htg_per_usd, source: "manuel" }),
      });
      await load();
    },
    [load],
  );

  const t = DICT[lang];

  return (
    <AppShell>
      {!data ? (
        <div className="flex min-h-screen items-center justify-center bg-nx-bg text-nx-mute">
          {err ? (
            <div className="space-y-3 text-center">
              <p className="text-nx-hot">
                {t.error} : {err}
              </p>
              <button onClick={load} className="rounded border border-nx-line px-3 py-1.5 text-sm hover:text-nx-cyan">
                {t.refresh}
              </button>
            </div>
          ) : (
            <div className="space-y-3 text-center">
              <div className="relative mx-auto h-0.5 w-48 overflow-hidden bg-nx-line">
                <div className="absolute inset-y-0 w-1/2 animate-scan bg-nx-cyan" />
              </div>
              <p className="text-sm">{t.loading}</p>
            </div>
          )}
        </div>
      ) : (
        <DashboardView
          o={data}
          c={{
            lang,
            setLang,
            currency,
            setCurrency,
            days,
            setDays: (d) => setDaysPref(String(d)),
            warehouseId,
            setWarehouseId,
            onRefresh: load,
            onSaveRate: saveRate,
            refreshing,
          }}
        />
      )}
      {data && err && (
        <div className="fixed bottom-4 right-4 rounded-lg border border-nx-hot/50 bg-nx-panel px-3 py-2 text-xs text-nx-hot shadow-hot">
          {t.error} : {err}
        </div>
      )}
    </AppShell>
  );
}
