"use client";
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

type Page<T> = { items: T[]; total: number; page: number; size: number; pages: number };

export function useList<T>(resource: string, initialSort = "name", filters: Record<string, string> = {}) {
  // Filtres supplémentaires (ex. supplier_id) ; les valeurs vides sont ignorées
  const filterKey = JSON.stringify(Object.entries(filters).filter(([, v]) => v !== ""));
  const [items, setItems] = useState<T[]>([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(0);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState(initialSort);
  const [dir, setDir] = useState<"asc" | "desc">("asc");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        q, sort, dir, page: String(page), size: String(size),
      });
      for (const [k, v] of JSON.parse(filterKey) as [string, string][]) params.set(k, v);
      const res = await apiFetch<Page<T>>(`/api/v1/${resource}?${params.toString()}`);
      setItems(res.items);
      setTotal(res.total);
      setPages(res.pages);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [resource, q, sort, dir, page, size, filterKey]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { setPage(1); }, [q, sort, dir, size, filterKey]);

  function toggleSort(col: string) {
    if (sort === col) setDir(dir === "asc" ? "desc" : "asc");
    else { setSort(col); setDir("asc"); }
  }

  return {
    items, total, pages, page, size, q, sort, dir, loading, error,
    setPage, setSize, setQ, toggleSort, reload: load,
  };
}
