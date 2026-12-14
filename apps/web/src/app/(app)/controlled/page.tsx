"use client";
import ResourceList, { fmtDateTime, shortId } from "@/components/ResourceList";

type C = { id: string; medication_id: string; batch_id: string; direction: string; quantity: number; performed_at: string; witness_by: string | null; notes: string | null };

export default function Page() {
  return (
    <ResourceList<C>
      title="Médicaments réglementés"
      subtitle="Registre immuable (DPM/MT) : aucune ligne ne peut être modifiée ni supprimée."
      endpoint="/api/v1/controlled/register"
      columns={[
        { label: "Date", render: (r) => fmtDateTime(r.performed_at) },
        { label: "Sens", render: (r) => (r.direction === "in" ? "Entrée" : "Sortie") },
        { label: "Médicament", render: (r) => shortId(r.medication_id) },
        { label: "Lot", render: (r) => shortId(r.batch_id) },
        { label: "Quantité", render: (r) => r.quantity, align: "right" },
        {
          label: "Contresignature",
          render: (r) => (r.witness_by ? "✓" : <span className="text-red-600">Manquante</span>),
        },
        { label: "Note", render: (r) => r.notes ?? "" },
      ]}
    />
  );
}
