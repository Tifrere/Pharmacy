"use client";
import ResourceList, { fmtDateTime } from "@/components/ResourceList";

type E = { id: string; description: string; severity: string; reported_at: string; status: string; regulatory_ref: string | null };

export default function Page() {
  return (
    <ResourceList<E>
      title="Pharmacovigilance"
      subtitle="Effets indésirables déclarés."
      endpoint="/api/v1/pharmacovigilance/events"
      columns={[
        { label: "Date", render: (r) => fmtDateTime(r.reported_at) },
        { label: "Gravité", render: (r) => r.severity },
        { label: "Description", render: (r) => r.description },
        { label: "Statut", render: (r) => r.status },
        { label: "Réf. autorité", render: (r) => r.regulatory_ref ?? "—" },
      ]}
    />
  );
}
