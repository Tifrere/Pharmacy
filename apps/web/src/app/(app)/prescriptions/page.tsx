"use client";
import ResourceList, { fmtDate, shortId } from "@/components/ResourceList";

type Rx = { id: string; patient_id: string; prescriber_name: string | null; issued_date: string; source: string; status: string; lines: unknown[] };
const STATUS: Record<string, string> = {
  received: "Reçue", validated: "Validée", partially_dispensed: "Partielle", dispensed: "Délivrée", rejected: "Rejetée", expired: "Expirée",
};

export default function Page() {
  return (
    <ResourceList<Rx>
      title="Ordonnances"
      subtitle="Une ordonnance doit être validée par un pharmacien avant toute délivrance."
      endpoint="/api/v1/prescriptions"
      columns={[
        { label: "Date", render: (r) => fmtDate(r.issued_date) },
        { label: "Patient", render: (r) => shortId(r.patient_id) },
        { label: "Prescripteur", render: (r) => r.prescriber_name ?? "—" },
        { label: "Source", render: (r) => r.source },
        { label: "Lignes", render: (r) => r.lines.length, align: "right" },
        { label: "Statut", render: (r) => STATUS[r.status] ?? r.status },
      ]}
    />
  );
}
