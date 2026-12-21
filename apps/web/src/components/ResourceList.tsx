"use client";
import { tx, locale } from "@/lib/i18n";
import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import ErrorBanner from "@/components/ErrorBanner";
import { apiFetch } from "@/lib/api";

/* Liste paginée en lecture seule pour les modules dont l'écran complet reste à faire.
   Les données viennent de l'API (format Page : items, total, page, pages). */

export type Column<T> = { label: string; render: (row: T) => React.ReactNode; align?: "right" };

type PageData<T> = { items: T[]; total: number; page: number; size: number; pages: number };

export default function ResourceList<T extends { id: string }>({
  title,
  subtitle,
  endpoint,
  columns,
  note,
}: {
  title: string;
  subtitle?: string;
  endpoint: string;
  columns: Column<T>[];
  note?: string;
}) {
  const [data, setData] = useState<PageData<T> | null>(null);
  const [page, setPage] = useState(1);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const sep = endpoint.includes("?") ? "&" : "?";
      setData(await apiFetch<PageData<T>>(`${endpoint}${sep}page=${page}&size=20`));
      setErr(null);
    } catch (e: any) {
      setErr(e?.message ?? tx("Erreur"));
    }
  }, [endpoint, page]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <AppShell>
      <div className="space-y-4 p-8">
        <header>
          <h1 className="text-2xl font-bold">{title}</h1>
          {subtitle && <p className="text-sm text-slate-500">{subtitle}</p>}
        </header>
        {note && <p className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800">{note}</p>}
        {err && <ErrorBanner message={err} />}
        {!data && !err && <p className="text-sm text-slate-500">{tx("Chargement…")}</p>}
        {data && (
          <>
            <div className="overflow-x-auto rounded border bg-white">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-left text-slate-500">
                  <tr>
                    {columns.map((c) => (
                      <th key={c.label} className={`px-3 py-2 font-medium ${c.align === "right" ? "text-right" : ""}`}>
                        {c.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data.items.length === 0 && (
                    <tr>
                      <td colSpan={columns.length} className="px-3 py-6 text-center text-slate-400">
                        {tx("Aucun élément")}
                      </td>
                    </tr>
                  )}
                  {data.items.map((row) => (
                    <tr key={row.id} className="hover:bg-slate-50">
                      {columns.map((c) => (
                        <td key={c.label} className={`px-3 py-2 ${c.align === "right" ? "text-right tabular-nums" : ""}`}>
                          {c.render(row)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between text-sm text-slate-500">
              <span>{data.total} {tx("élément(s)")}</span>
              <div className="space-x-2">
                <button className="rounded border px-2 py-1 disabled:opacity-40" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  ←
                </button>
                <span>
                  {data.page} / {Math.max(data.pages, 1)}
                </span>
                <button className="rounded border px-2 py-1 disabled:opacity-40" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>
                  →
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </AppShell>
  );
}

export const fmtDate = (v: string | null | undefined) =>
  v ? new Date(v).toLocaleDateString(locale(), { day: "2-digit", month: "short", year: "numeric" }) : "—";
export const fmtDateTime = (v: string | null | undefined) =>
  v ? new Date(v).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }) : "—";
export const fmtHTG = (v: number) => `${new Intl.NumberFormat(locale()).format(Math.round(v))} HTG`;
export const shortId = (v: string | null | undefined) => (v ? v.slice(0, 8) : "—");
