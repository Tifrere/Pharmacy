"use client";
/* Rend l'application seulement côté navigateur, une fois la langue connue (évite un premier rendu en français). */
import { useEffect, useState } from "react";
import { getLang } from "@/lib/i18n";

export default function LangGate({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    document.documentElement.lang = getLang();
    setReady(true);
  }, []);
  return ready ? <>{children}</> : null;
}
