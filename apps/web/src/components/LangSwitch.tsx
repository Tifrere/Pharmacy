"use client";
import { getLang, setLang, type UiLang } from "@/lib/i18n";

export default function LangSwitch({ className = "" }: { className?: string }) {
  const cur = getLang();
  return (
    <div className={`inline-flex rounded-lg border border-nx-line p-0.5 text-xs ${className}`} role="group" aria-label="Langue / Language">
      {(["fr", "en"] as UiLang[]).map((l) => (
        <button key={l} type="button" aria-pressed={cur === l} onClick={() => cur !== l && setLang(l)}
                className={`rounded px-2 py-1 ${cur === l ? "bg-nx-cyan/15 text-nx-cyan" : "text-nx-mute hover:text-nx-ink"}`}>
          {l.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
