"use client";
import ResourceList, { fmtDate, fmtHTG } from "@/components/ResourceList";

type PO = { id: string; order_number: string; status: string; order_date: string; expected_date: string | null; total_amount: number };
const STATUS: Record<string, string> = { draft: "Brouillon", sent: "Envoyée", partial: "Reçue en partie", received: "Reçue", cancelled: "Annulée" };

export default function Page() {
  return (
    <ResourceList<PO>
      title="Commandes fournisseurs"
      endpoint="/api/v1/purchase-orders"
      columns={[
        { label: "N°", render: (r) => r.order_number },
        { label: "Date", render: (r) => fmtDate(r.order_date) },
        { label: "Prévue", render: (r) => fmtDate(r.expected_date) },
        { label: "Montant", render: (r) => fmtHTG(r.total_amount), align: "right" },
        { label: "Statut", render: (r) => STATUS[r.status] ?? r.status },
      ]}
    />
  );
}
