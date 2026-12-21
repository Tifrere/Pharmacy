import { tx, locale } from "@/lib/i18n";
import Link from "next/link";

const fmt = (v: number) => new Intl.NumberFormat(locale(), { maximumFractionDigits: 2 }).format(v);

/** Prix public appliqué aujourd'hui (HTG, hors taxes), promotion en cours, ou lien vers l'écran Prix. */
export default function PriceCell({ price, promo }: { price?: number | null; promo?: number | null }) {
  if (price === null || price === undefined) {
    return (
      <Link href="/prix" className="whitespace-nowrap text-xs text-nx-amber hover:underline" title={tx("Sans prix, l'article ne peut pas être vendu")}>
        {tx("▲ Sans prix")}
      </Link>
    );
  }
  if (promo !== null && promo !== undefined && promo < price) {
    return (
      <span className="whitespace-nowrap tabular-nums">
        <span className="text-nx-ink">{fmt(promo)} HTG</span>{" "}
        <span className="text-xs text-nx-mute line-through">{fmt(price)}</span>
      </span>
    );
  }
  return <span className="whitespace-nowrap tabular-nums">{fmt(price)} HTG</span>;
}
