"use client";
import ResourceList, { fmtDateTime, shortId } from "@/components/ResourceList";

type T = { id: string; type: string; from_warehouse_id: string; to_warehouse_id: string; status: string; shipped_at: string | null; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<T>
      title="Transferts"
      subtitle="Entre officines et dépôts."
      endpoint="/api/v1/transfers"
      columns={[
        { label: "Type", render: (r) => r.type },
        { label: "De", render: (r) => shortId(r.from_warehouse_id) },
        { label: "Vers", render: (r) => shortId(r.to_warehouse_id) },
        { label: "Lignes", render: (r) => r.lines.length, align: "right" },
        { label: "Expédié", render: (r) => fmtDateTime(r.shipped_at) },
        { label: "Statut", render: (r) => r.status },
      ]}
    />
  );
}
