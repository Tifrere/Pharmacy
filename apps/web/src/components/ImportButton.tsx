"use client";
import { tx } from "@/lib/i18n";
import { useRef, useState } from "react";
import { apiFetch } from "@/lib/api";

export default function ImportButton({
  entity,
  onDone,
}: {
  entity: string;
  onDone: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function onChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const token = localStorage.getItem("access_token");
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/imports/${entity}`,
        {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
          body: fd,
        }
      );
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
      const data = await res.json();
      setMsg(tx("✅ {0} créés, {1} ignorés", data.created, data.skipped));
      onDone();
    } catch (err: any) {
      setMsg(`❌ ${err.message}`);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function downloadTemplate() {
    try {
      const data = await apiFetch<{ content: string; filename: string }>(
        `/api/v1/imports/templates/${entity}`,
        { skipAuth: true }
      );
      const blob = new Blob([data.content], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = data.filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e: any) {
      alert(e.message);
    }
  }

  return (
    <div className="flex items-center gap-2">
      <input
        ref={inputRef}
        type="file"
        accept=".csv,.xlsx"
        onChange={onChange}
        className="hidden"
      />
      <button
        className="border px-3 py-2 rounded text-sm disabled:opacity-50"
        onClick={() => inputRef.current?.click()}
        disabled={busy}
      >
        {busy ? tx("Import…") : tx("Importer")}
      </button>
      <button
        className="text-xs text-slate-500 hover:underline"
        onClick={downloadTemplate}
        type="button"
      >
        {tx("Modèle CSV")}
      </button>
      {msg && <span className="text-xs">{msg}</span>}
    </div>
  );
}
