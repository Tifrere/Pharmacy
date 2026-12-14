"use client";
import ResourceList, { fmtDateTime, fmtHTG, shortId } from "@/components/ResourceList";

type D = { id: string; prescription_id: string | null; dispensed_at: string; total_amount: number; insurance_covered: number; patient_paid: number; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<D>
      title="Délivrances"
      subtitle="Délivrances sur ordonnance, lots choisis en FEFO."
      endpoint="/api/v1/dispensings"
      columns={[
        { label: "Date", render: (r) => fmtDateTime(r.dispensed_at) },
        { label: "Ordonnance", render: (r) => shortId(r.prescription_id) },
        { label: "Lignes", render: (r) => r.lines.length, align: "right" },
        { label: "Total", render: (r) => fmtHTG(r.total_amount), align: "right" },
        { label: "Assurance", render: (r) => fmtHTG(r.insurance_covered), align: "right" },
        { label: "Patient", render: (r) => fmtHTG(r.patient_paid), align: "right" },
      ]}
    />
  );
}
