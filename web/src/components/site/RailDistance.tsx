import { formatDate, formatKm } from "@/lib/format";
import { CONFIDENCE_LABEL, type SiteDetail } from "@/lib/sites";

/**
 * Distance to the nearest railway line in use (TAK question 1.24, a risk item: dangerous goods travel by rail).
 * Information only: it does not change the score. Hidden for sites stored before the fact existed.
 */
export function RailDistance({ features }: { features: SiteDetail["features"] }) {
  const fact = features.dist_rail_km;
  if (!fact || typeof fact.value !== "number") return null;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="rail-title" data-testid="rail-distance">
      <h2 id="rail-title" className="text-base font-semibold">
        Otoczenie
      </h2>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        <dt>Linia kolejowa</dt>
        <dd className="text-right font-medium tabular-nums">{formatKm(fact.value)}</dd>
      </dl>
      <p className="mt-3 text-xs text-muted-foreground">
        Odległość w linii prostej do najbliższej czynnej linii (bez bocznic i torów stacyjnych); koleją jeżdżą też
        towary niebezpieczne. Tylko informacja, nie wpływa na wynik. Źródło: {fact.source_id}
        {fact.as_of ? `, ${formatDate(fact.as_of)}` : ""} ({CONFIDENCE_LABEL[fact.confidence].toLowerCase()}).
      </p>
    </section>
  );
}
