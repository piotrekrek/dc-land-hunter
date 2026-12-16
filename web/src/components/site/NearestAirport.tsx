import { formatDate, formatNumber } from "@/lib/format";
import { CONFIDENCE_LABEL, type SiteDetail } from "@/lib/sites";

/**
 * The nearest passenger airport with scheduled traffic (TAK question 1.26), from the list in scoring.yaml.
 * Information only: it does not change the score. Hidden for sites stored before the fact existed.
 */
export function NearestAirport({ features }: { features: SiteDetail["features"] }) {
  const km = features.dist_airport_km;
  const name = features.airport_name?.value;
  if (!km || typeof km.value !== "number" || typeof name !== "string") return null;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="airport-title" data-testid="nearest-airport">
      <h2 id="airport-title" className="text-base font-semibold">
        Najbliższe lotnisko
      </h2>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        <dt>Lotnisko {name}</dt>
        <dd className="text-right font-medium tabular-nums">{formatNumber(km.value, km.value < 10 ? 1 : 0)} km</dd>
      </dl>
      <p className="mt-3 text-xs text-muted-foreground">
        Odległość w linii prostej, nie czas dojazdu. Tylko informacja, nie wpływa na wynik. Źródło: {km.source_id}
        {km.as_of ? `, ${formatDate(km.as_of)}` : ""} ({CONFIDENCE_LABEL[km.confidence].toLowerCase()}).
      </p>
    </section>
  );
}
