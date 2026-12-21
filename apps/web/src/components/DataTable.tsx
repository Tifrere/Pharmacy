"use client";
import { tx } from "@/lib/i18n";
import { ReactNode } from "react";

export type Column<T> = {
  key: string;
  label: string;
  sortable?: boolean;
  render?: (row: T) => ReactNode;
};

export default function DataTable<T extends { id: string }>({
  columns, rows, loading, onEdit, onDelete, sort, dir, onSort,
}: {
  columns: Column<T>[];
  rows: T[];
  loading?: boolean;
  onEdit?: (row: T) => void;
  onDelete?: (row: T) => void;
  sort?: string;
  dir?: "asc" | "desc";
  onSort?: (key: string) => void;
}) {
  return (
    <div className="bg-white border rounded overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-slate-600">
          <tr>
            {columns.map((c) => (
              <th key={c.key} className="text-left px-3 py-2 font-medium">
                {c.sortable && onSort ? (
                  <button className="flex items-center gap-1" onClick={() => onSort(c.key)}>
                    {c.label}
                    {sort === c.key && <span className="text-xs">{dir === "asc" ? "▲" : "▼"}</span>}
                  </button>
                ) : (
                  c.label
                )}
              </th>
            ))}
            {(onEdit || onDelete) && <th className="px-3 py-2 w-32" />}
          </tr>
        </thead>
        <tbody>
          {loading && (
            <tr><td colSpan={columns.length + 1} className="px-3 py-6 text-center text-slate-400">{tx("Chargement…")}</td></tr>
          )}
          {!loading && rows.length === 0 && (
            <tr><td colSpan={columns.length + 1} className="px-3 py-6 text-center text-slate-400">{tx("Aucun résultat")}</td></tr>
          )}
          {!loading && rows.map((row) => (
            <tr key={row.id} className="border-t">
              {columns.map((c) => (
                <td key={c.key} className="px-3 py-2">
                  {c.render ? c.render(row) : String((row as any)[c.key] ?? "")}
                </td>
              ))}
              {(onEdit || onDelete) && (
                <td className="px-3 py-2 text-right space-x-2 whitespace-nowrap">
                  {onEdit && <button className="text-blue-600 hover:underline" onClick={() => onEdit(row)}>{tx("Éditer")}</button>}
                  {onDelete && <button className="text-red-600 hover:underline" onClick={() => onDelete(row)}>{tx("Suppr.")}</button>}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
