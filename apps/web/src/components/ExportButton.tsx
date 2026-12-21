"use client";
import { tx } from "@/lib/i18n";
import { downloadBlob } from "@/lib/csv";

export default function ExportButton({ entity }: { entity: string }) {
  async function download(fmt: "csv" | "xlsx") {
    const token = localStorage.getItem("access_token");
    const url = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/exports/${entity}?fmt=${fmt}`;
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!res.ok) {
      alert(tx("Erreur export: {0}", res.status));
      return;
    }
    const blob = await res.blob();
    const cd = res.headers.get("Content-Disposition") ?? "";
    const match = /filename="([^"]+)"/.exec(cd);
    downloadBlob(blob, match?.[1] ?? `${entity}.${fmt}`);
  }

  return (
    <div className="flex items-center gap-2">
      <button
        className="border px-3 py-2 rounded text-sm"
        onClick={() => download("csv")}
      >
        {tx("Export CSV")}
      </button>
      <button
        className="border px-3 py-2 rounded text-sm"
        onClick={() => download("xlsx")}
      >
        {tx("Export Excel")}
      </button>
    </div>
  );
}
