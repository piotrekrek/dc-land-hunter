import { formatDate, formatNumber } from "@/lib/format";
import { CONFIDENCE_LABEL, type SiteDetail } from "@/lib/sites";

/**
 * The second-nearest operator GPZ (backlog B2): a data centre wants a full backup feed, ideally from another
 * station. Information only: it does not change the score. Hidden for sites stored before the fact existed.
 */
export function BackupGpz({ features }: { features: SiteDetail["features"] }) {
  const fact = features.dist_second_gpz_km;
  if (!fact || typeof fact.value !== "number") return null;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="backup-gpz-title" data-testid="backup-gpz">
      <h2 id="backup-gpz-title" className="text-base font-semibold">
        Zasilanie rezerwowe
      </h2>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        <dt>Drugi najbliższy GPZ operatora</dt>
        <dd className="text-right font-medium tabular-nums">{formatNumber(fact.value)} km</dd>
      </dl>
      <p className="mt-3 text-xs text-muted-foreground">
        Odległość w linii prostej. Tylko informacja, nie wpływa na wynik. Źródło: {fact.source_id}
        {fact.as_of ? `, ${formatDate(fact.as_of)}` : ""} ({CONFIDENCE_LABEL[fact.confidence].toLowerCase()}).
      </p>
    </section>
  );
}
