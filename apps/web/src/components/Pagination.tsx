"use client";

import { tx } from "@/lib/i18n";
export default function Pagination({
  page, pages, total, size, onPage, onSize,
}: {
  page: number;
  pages: number;
  total: number;
  size: number;
  onPage: (p: number) => void;
  onSize?: (s: number) => void;
}) {
  return (
    <div className="flex items-center justify-between text-sm text-slate-600">
      <div>
        {total} {tx("résultat")}{total !== 1 ? "s" : ""}
        {onSize && (
          <select
            className="ml-2 border rounded px-2 py-1"
            value={size}
            onChange={(e) => onSize(parseInt(e.target.value, 10))}
          >
            {[10, 20, 50, 100].map((s) => (
              <option key={s} value={s}>{s} / page</option>
            ))}
          </select>
        )}
      </div>
      <div className="flex items-center gap-2">
        <button className="border rounded px-2 py-1 disabled:opacity-40" disabled={page <= 1} onClick={() => onPage(page - 1)}>‹</button>
        <span>{tx("Page")} {page} / {Math.max(pages, 1)}</span>
        <button className="border rounded px-2 py-1 disabled:opacity-40" disabled={page >= pages} onClick={() => onPage(page + 1)}>›</button>
      </div>
    </div>
  );
}
