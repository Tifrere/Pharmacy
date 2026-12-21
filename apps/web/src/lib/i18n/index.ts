/* Langue de l'interface : français (source) ou anglais.
 * Les textes restent écrits en français dans le code ; tx() renvoie la traduction anglaise
 * quand l'anglais est choisi (dictionnaire en.ts, clé = texte français). Changer de langue recharge la page. */
import EN from "./en";

export type UiLang = "fr" | "en";
export const LANG_KEY = "nx.lang";

let cached: UiLang | null = null;
export function getLang(): UiLang {
  if (cached) return cached;
  if (typeof window === "undefined") return "fr";
  const v = window.localStorage.getItem(LANG_KEY);
  cached = v === "en" ? "en" : "fr";
  return cached;
}

export function setLang(l: UiLang) {
  window.localStorage.setItem(LANG_KEY, l);
  document.cookie = `nx_lang=${l}; path=/; max-age=31536000; samesite=lax`;
  window.location.reload();
}

/** Locale des dates et des nombres. */
export const locale = () => (getLang() === "en" ? "en-US" : "fr-FR");

const missing = new Set<string>();
/** Traduit un texte français ; {0}, {1}… sont remplacés par les arguments. */
export function tx(src: string, ...args: unknown[]): string {
  let s = src;
  if (getLang() === "en") {
    const e = EN[src];
    if (e !== undefined) s = e;
    else if (process.env.NODE_ENV !== "production" && !missing.has(src)) {
      missing.add(src);
      console.warn("[i18n] missing:", src);
    }
  }
  return args.length ? s.replace(/\{(\d+)\}/g, (m, i) => (Number(i) < args.length ? String(args[Number(i)]) : m)) : s;
}
