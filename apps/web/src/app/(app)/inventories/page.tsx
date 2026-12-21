"use client";
import { tx } from "@/lib/i18n";
import ResourceList, { shortId } from "@/components/ResourceList";

type I = { id: string; warehouse_id: string; status: string; notes: string | null; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<I>
      title={tx("Inventaires physiques")}
      endpoint="/api/v1/inventories"
      columns={[
        { label: tx("Entrepôt"), render: (r) => shortId(r.warehouse_id) },
        { label: tx("Lignes"), render: (r) => r.lines.length, align: "right" },
        { label: tx("Statut"), render: (r) => r.status },
        { label: tx("Notes"), render: (r) => r.notes ?? "" },
      ]}
    />
  );
}
