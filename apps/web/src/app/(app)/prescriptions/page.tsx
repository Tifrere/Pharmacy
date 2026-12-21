"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDate, shortId } from "@/components/ResourceList";

type Rx = { id: string; patient_id: string; prescriber_name: string | null; issued_date: string; source: string; status: string; lines: unknown[] };
const STATUS: Record<string, string> = {
  received: tx("Reçue"), validated: tx("Validée"), partially_dispensed: tx("Partielle"), dispensed: tx("Délivrée"), rejected: tx("Rejetée"), expired: tx("Expirée"),
};

export default function Page() {
  return (
    <ResourceList<Rx>
      title={tx("Ordonnances")}
      subtitle={tx("Une ordonnance doit être validée par un pharmacien avant toute délivrance.")}
      endpoint="/api/v1/prescriptions"
      columns={[
        { label: tx("Date"), render: (r) => fmtDate(r.issued_date) },
        { label: tx("Patient"), render: (r) => shortId(r.patient_id) },
        { label: tx("Prescripteur"), render: (r) => r.prescriber_name ?? "—" },
        { label: tx("Source"), render: (r) => r.source },
        { label: tx("Lignes"), render: (r) => r.lines.length, align: "right" },
        { label: tx("Statut"), render: (r) => STATUS[r.status] ?? r.status },
      ]}
    />
  );
}
