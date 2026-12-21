import { locale } from "@/lib/i18n";
import type { Currency, Lang } from "./types";

const nf = (digits = 0) =>
  new Intl.NumberFormat(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Les montants arrivent en HTG ; l'USD est calculé au taux du jour. */
export function money(htg: number, cur: Currency, rate: number, compact = false): string {
  return display(cur === "HTG" ? htg : htg / rate, cur, compact);
}

/** Formate une valeur déjà exprimée dans la devise d'affichage. */
export function display(v: number, cur: Currency, compact = false): string {
  if (compact && Math.abs(v) >= 1000) {
    const k = v >= 1_000_000 ? `${nf(1).format(v / 1_000_000)} M` : `${nf(v >= 10_000 || v % 1000 === 0 ? 0 : 1).format(v / 1000)} k`;
    return cur === "HTG" ? `${k} HTG` : `$${k}`;
  }
  return cur === "HTG" ? `${nf(0).format(v)} HTG` : `$${nf(2).format(v)}`;
}

export const num = (v: number, digits = 0) => nf(digits).format(v);
export const pct = (v: number | null) => (v === null ? "—" : `${nf(1).format(v)} %`);

export function shortDate(iso: string, lang: Lang): string {
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString(locale(), { day: "2-digit", month: "short" });
}
