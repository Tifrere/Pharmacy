"use client";
import { tx } from "@/lib/i18n";
import { useState } from "react";
import AppShell from "@/components/AppShell";
import BarcodeScanner from "@/components/BarcodeScanner";
import { apiFetch } from "@/lib/api";

type ScanResult =
  | { kind: "location"; location_id: string; location_code: string; location_name: string;
      is_blocked: boolean; warehouse_id: string | null; warehouse_name: string | null }
  | { kind: "medication"; item_type: string; item_id: string; name: string; code: string;
      available_quantity: number; total_quantity: number; reserved_quantity: number;
      is_controlled: boolean; requires_prescription: boolean;
      lots: { batch_id: string; lot_number: string; expiry_date: string;
              total_quantity: number;
              locations: { location_code: string; warehouse_name: string; quantity: number }[] }[] }
  | { kind: "product"; item_type: string; item_id: string; name: string; code: string;
      available_quantity: number; total_quantity: number; lots: any[] }
  | { kind: "batch"; item_type: string; item_id: string; lot_number: string;
      expiry_date: string; batch_status: string; available_quantity: number }
  | { kind: "unknown"; code: string };

export default function ScanPage() {
  const [result, setResult] = useState<ScanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function handleScan(code: string) {
    setLoading(true); setErr(null); setResult(null);
    try {
      const res = await apiFetch<ScanResult>("/api/v1/stock/by-barcode", {
        method: "GET",
      });
      // GET avec query : on utilise fetch direct car apiFetch ne gère pas les params
      const token = localStorage.getItem("access_token");
      const url = `${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/api/v1/stock/by-barcode?code=${encodeURIComponent(code)}`;
      const r = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : undefined });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setResult(await r.json());
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <AppShell>
      <div className="p-8 max-w-2xl space-y-6">
        <header>
          <h1 className="text-2xl font-bold">{tx("Scanner")}</h1>
          <p className="text-sm text-slate-500">
            {tx("Scannez un emplacement, un médicament, un produit ou un lot.")}
          </p>
        </header>

        <BarcodeScanner onScan={handleScan} />

        {loading && <p className="text-slate-500">{tx("Recherche…")}</p>}
        {err && <p className="text-red-600">{err}</p>}
        {result && <ResultCard result={result} />}
      </div>
    </AppShell>
  );
}

function ResultCard({ result }: { result: ScanResult }) {
  if (result.kind === "unknown") {
    return (
      <div className="border rounded p-4 bg-yellow-50">
        <p className="font-medium">{tx("Code non reconnu")}</p>
        <p className="text-sm text-slate-600 font-mono">{result.code}</p>
      </div>
    );
  }
  if (result.kind === "location") {
    return (
      <div className="border rounded p-4 space-y-1">
        <p className="font-medium">{tx("Emplacement")} {result.location_code}</p>
        <p className="text-sm text-slate-600">{result.location_name}</p>
        <p className="text-sm">{tx("Entrepôt :")} {result.warehouse_name}</p>
        {result.is_blocked && <p className="text-red-600 text-sm">{tx("⛔ Bloqué")}</p>}
      </div>
    );
  }
  // medication | product | batch : affiche stock + lots
  const lots = (result as any).lots ?? [];
  return (
    <div className="border rounded p-4 space-y-3">
      <div>
        <p className="font-medium">
          {result.kind === "batch" ? tx("Lot {0}", (result as any).lot_number) : (result as any).name}
        </p>
        <p className="text-sm text-slate-500">
          {result.kind === "batch" && <>{tx("Expire :")} {(result as any).expiry_date} · </>}
          {tx("Disponible :")} <span className="font-medium">{(result as any).available_quantity}</span>
          {" "}(total {(result as any).total_quantity}{tx(", réservé")} {(result as any).reserved_quantity ?? 0})
        </p>
        {(result as any).is_controlled && (
          <p className="text-xs text-red-600">{tx("Médicament réglementé")}</p>
        )}
      </div>

      {lots.length > 0 && (
        <table className="w-full text-sm border-t">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th className="text-left px-2 py-1">{tx("Lot")}</th>
              <th className="text-left px-2 py-1">{tx("Péremption")}</th>
              <th className="text-left px-2 py-1">{tx("Qté")}</th>
              <th className="text-left px-2 py-1">{tx("Emplacement")}</th>
            </tr>
          </thead>
          <tbody>
            {lots.map((lot: any) => (
              <tr key={lot.batch_id} className="border-t">
                <td className="px-2 py-1 font-mono">{lot.lot_number}</td>
                <td className="px-2 py-1">{lot.expiry_date}</td>
                <td className="px-2 py-1">{lot.total_quantity}</td>
                <td className="px-2 py-1 text-xs">
                  {lot.locations.map((l: any, i: number) => (
                    <div key={i}>{l.warehouse_name} / {l.location_code} : {l.quantity}</div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
