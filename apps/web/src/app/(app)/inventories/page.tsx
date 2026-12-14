"use client";
import ResourceList, { shortId } from "@/components/ResourceList";

type I = { id: string; warehouse_id: string; status: string; notes: string | null; lines: unknown[] };

export default function Page() {
  return (
    <ResourceList<I>
      title="Inventaires physiques"
      endpoint="/api/v1/inventories"
      columns={[
        { label: "Entrepôt", render: (r) => shortId(r.warehouse_id) },
        { label: "Lignes", render: (r) => r.lines.length, align: "right" },
        { label: "Statut", render: (r) => r.status },
        { label: "Notes", render: (r) => r.notes ?? "" },
      ]}
    />
  );
}
