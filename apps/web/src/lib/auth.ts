const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

let refreshing: Promise<string | null> | null = null;

async function doRefresh(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const rt = localStorage.getItem("refresh_token");
  if (!rt) return null;
  const res = await fetch(`${API}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: rt }),
  });
  if (!res.ok) {
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    return null;
  }
  const data = await res.json();
  localStorage.setItem("access_token", data.access_token);
  localStorage.setItem("refresh_token", data.refresh_token);
  return data.access_token as string;
}

export async function getFreshToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const t = localStorage.getItem("access_token");
  if (t) return t;
  if (!refreshing) refreshing = doRefresh().finally(() => (refreshing = null));
  return refreshing;
}

export async function tryRefresh(): Promise<string | null> {
  if (!refreshing) refreshing = doRefresh().finally(() => (refreshing = null));
  return refreshing;
}
