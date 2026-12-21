"use client";
import { tx } from "@/lib/i18n";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/lib/api";
import LangSwitch from "@/components/LangSwitch";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tenant, setTenant] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setLoading(true);
    try {
      const res = await apiFetch<{ access_token: string; refresh_token: string }>(
        "/api/v1/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password, tenant_slug: tenant }),
          skipAuth: true,
        }
      );
      localStorage.setItem("access_token", res.access_token);
      localStorage.setItem("refresh_token", res.refresh_token);
      router.push("/dashboard");
    } catch (e: any) {
      setErr(e.message ?? tx("Erreur"));
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center">
      <form onSubmit={onSubmit} className="w-full max-w-sm space-y-3 bg-white p-8 rounded shadow">
        <div className="flex items-center justify-between gap-2"><h1 className="text-2xl font-bold">{tx("NEURYNEX Pharmacy")}</h1><LangSwitch /></div>
        <p className="text-sm text-slate-500">{tx("Pharmacy Management & Intelligence")}</p>
        <input
          className="border p-2 w-full rounded"
          placeholder={tx("Slug pharmacie")}
          value={tenant}
          onChange={(e) => setTenant(e.target.value)}
          required
        />
        <input
          className="border p-2 w-full rounded"
          placeholder={tx("Email")}
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
        />
        <input
          className="border p-2 w-full rounded"
          placeholder={tx("Mot de passe")}
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        {err && <p className="text-red-600 text-sm">{err}</p>}
        <button
          className="bg-black text-white p-2 w-full rounded disabled:opacity-50"
          disabled={loading}
        >
          {loading ? tx("Connexion…") : tx("Se connecter")}
        </button>
      </form>
    </main>
  );
}
