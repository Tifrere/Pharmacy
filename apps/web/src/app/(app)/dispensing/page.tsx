"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDateTime, fmtHTG, shortId } from "@/components/ResourceList";

type D = { id: string; prescription_id: string | null; dispensed_at: string; total_amount: number; insurance_covered: number; patient_paid: number; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<D>
      title={tx("Délivrances")}
      subtitle={tx("Délivrances sur ordonnance, lots choisis en FEFO.")}
      endpoint="/api/v1/dispensings"
      columns={[
        { label: tx("Date"), render: (r) => fmtDateTime(r.dispensed_at) },
        { label: tx("Ordonnance"), render: (r) => shortId(r.prescription_id) },
        { label: tx("Lignes"), render: (r) => r.lines.length, align: "right" },
        { label: tx("Total"), render: (r) => fmtHTG(r.total_amount), align: "right" },
        { label: tx("Assurance"), render: (r) => fmtHTG(r.insurance_covered), align: "right" },
        { label: tx("Patient"), render: (r) => fmtHTG(r.patient_paid), align: "right" },
      ]}
    />
  );
}
