"use client";
import ResourceList, { fmtDateTime, fmtHTG } from "@/components/ResourceList";

type S = { id: string; sale_number: string; sold_at: string; total: number; status: string; offline_created: boolean };
const STATUS: Record<string, string> = { completed: "Terminée", voided: "Annulée", refunded: "Remboursée" };

export default function Page() {
  return (
    <ResourceList<S>
      title="Ventes & POS"
      subtitle="Ventes au comptoir enregistrées."
      endpoint="/api/v1/pos/sales"
      note="L'écran de caisse (saisie d'une vente, scan, encaissement, mode hors ligne) reste à construire. L'API POST /api/v1/pos/sales est prête."
      columns={[
        { label: "N°", render: (r) => r.sale_number },
        { label: "Date", render: (r) => fmtDateTime(r.sold_at) },
        { label: "Total", render: (r) => fmtHTG(r.total), align: "right" },
        { label: "Statut", render: (r) => STATUS[r.status] ?? r.status },
        { label: "Hors ligne", render: (r) => (r.offline_created ? "Oui" : "Non") },
      ]}
    />
  );
}
