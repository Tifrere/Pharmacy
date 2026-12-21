"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDateTime, shortId } from "@/components/ResourceList";

type C = { id: string; medication_id: string; batch_id: string; direction: string; quantity: number; performed_at: string; witness_by: string | null; notes: string | null };

export default function Page() {
  return (
    <ResourceList<C>
      title={tx("Médicaments réglementés")}
      subtitle={tx("Registre immuable (DPM/MT) : aucune ligne ne peut être modifiée ni supprimée.")}
      endpoint="/api/v1/controlled/register"
      columns={[
        { label: tx("Date"), render: (r) => fmtDateTime(r.performed_at) },
        { label: tx("Sens"), render: (r) => (r.direction === "in" ? tx("Entrée") : tx("Sortie")) },
        { label: tx("Médicament"), render: (r) => shortId(r.medication_id) },
        { label: tx("Lot"), render: (r) => shortId(r.batch_id) },
        { label: tx("Quantité"), render: (r) => r.quantity, align: "right" },
        {
          label: tx("Contresignature"),
          render: (r) => (r.witness_by ? "✓" : <span className="text-red-600">{tx("Manquante")}</span>),
        },
        { label: tx("Note"), render: (r) => r.notes ?? "" },
      ]}
    />
  );
}
