"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDateTime } from "@/components/ResourceList";

type E = { id: string; description: string; severity: string; reported_at: string; status: string; regulatory_ref: string | null };

export default function Page() {
  return (
    <ResourceList<E>
      title={tx("Pharmacovigilance")}
      subtitle={tx("Effets indésirables déclarés.")}
      endpoint="/api/v1/pharmacovigilance/events"
      columns={[
        { label: tx("Date"), render: (r) => fmtDateTime(r.reported_at) },
        { label: tx("Gravité"), render: (r) => r.severity },
        { label: tx("Description"), render: (r) => r.description },
        { label: tx("Statut"), render: (r) => r.status },
        { label: tx("Réf. autorité"), render: (r) => r.regulatory_ref ?? "—" },
      ]}
    />
  );
}
