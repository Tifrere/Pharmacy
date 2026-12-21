import { getFreshToken, tryRefresh } from "./auth";
import { getLang, tx } from "@/lib/i18n";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Opts = RequestInit & { skipAuth?: boolean };

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function doFetch(path: string, opts: Opts, token: string | null) {
  const headers = new Headers(opts.headers);
  headers.set("Content-Type", "application/json");
  headers.set("Accept-Language", getLang());
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(`${API}${path}`, { ...opts, headers });
}

export async function apiFetch<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const token = opts.skipAuth ? null : await getFreshToken();
  let res = await doFetch(path, opts, token);

  if (res.status === 401 && !opts.skipAuth) {
    const newToken = await tryRefresh();
    if (newToken) {
      res = await doFetch(path, opts, newToken);
    } else {
      if (typeof window !== "undefined") window.location.href = "/login";
      throw new Error(tx("Session expirée"));
    }
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : undefined;
    const msg =
      res.status === 403
        ? tx("Action non autorisée : {0}", detail ?? "permission manquante")
        : detail ?? `HTTP ${res.status}`;
    throw new ApiError(msg, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Vrai quand l'API n'a pas pu être jointe (coupure Internet, serveur éteint) : à distinguer d'un refus. */
export function isNetworkError(e: unknown): boolean {
  return !(e instanceof ApiError) && (e instanceof TypeError || (e instanceof Error && /fetch|network|réseau/i.test(e.message)));
}

export function logout() {
  if (typeof window !== "undefined") {
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    window.location.href = "/login";
  }
}
