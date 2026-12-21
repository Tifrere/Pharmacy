"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDateTime, fmtHTG } from "@/components/ResourceList";

type S = { id: string; sale_number: string; sold_at: string; total: number; status: string; offline_created: boolean };
const STATUS: Record<string, string> = { completed: tx("Terminée"), voided: tx("Annulée"), refunded: tx("Remboursée") };

export default function Page() {
  return (
    <ResourceList<S>
      title={tx("Ventes & POS")}
      subtitle={tx("Ventes au comptoir enregistrées.")}
      endpoint="/api/v1/pos/sales"
      note={tx("L'écran de caisse (saisie d'une vente, scan, encaissement, mode hors ligne) reste à construire. L'API POST /api/v1/pos/sales est prête.")}
      columns={[
        { label: "N°", render: (r) => r.sale_number },
        { label: tx("Date"), render: (r) => fmtDateTime(r.sold_at) },
        { label: tx("Total"), render: (r) => fmtHTG(r.total), align: "right" },
        { label: tx("Statut"), render: (r) => STATUS[r.status] ?? r.status },
        { label: tx("Hors ligne"), render: (r) => (r.offline_created ? tx("Oui") : tx("Non")) },
      ]}
    />
  );
}
