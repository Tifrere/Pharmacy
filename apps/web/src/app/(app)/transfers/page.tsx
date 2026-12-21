"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { fmtDateTime, shortId } from "@/components/ResourceList";

type T = { id: string; type: string; from_warehouse_id: string; to_warehouse_id: string; status: string; shipped_at: string | null; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<T>
      title={tx("Transferts")}
      subtitle={tx("Entre officines et dépôts.")}
      endpoint="/api/v1/transfers"
      columns={[
        { label: tx("Type"), render: (r) => r.type },
        { label: tx("De"), render: (r) => shortId(r.from_warehouse_id) },
        { label: tx("Vers"), render: (r) => shortId(r.to_warehouse_id) },
        { label: tx("Lignes"), render: (r) => r.lines.length, align: "right" },
        { label: tx("Expédié"), render: (r) => fmtDateTime(r.shipped_at) },
        { label: tx("Statut"), render: (r) => r.status },
      ]}
    />
  );
}
