"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDate, fmtHTG } from "@/components/ResourceList";

type PO = { id: string; order_number: string; status: string; order_date: string; expected_date: string | null; total_amount: number };
const STATUS: Record<string, string> = { draft: tx("Brouillon"), sent: tx("Envoyée"), partial: tx("Reçue en partie"), received: tx("Reçue"), cancelled: tx("Annulée") };

export default function Page() {
  return (
    <ResourceList<PO>
      title={tx("Commandes fournisseurs")}
      endpoint="/api/v1/purchase-orders"
      columns={[
        { label: "N°", render: (r) => r.order_number },
        { label: tx("Date"), render: (r) => fmtDate(r.order_date) },
        { label: tx("Prévue"), render: (r) => fmtDate(r.expected_date) },
        { label: tx("Montant"), render: (r) => fmtHTG(r.total_amount), align: "right" },
        { label: tx("Statut"), render: (r) => STATUS[r.status] ?? r.status },
      ]}
    />
  );
}
