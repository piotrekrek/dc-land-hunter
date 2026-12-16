import { formatDate, formatKm } from "@/lib/format";
import { CONFIDENCE_LABEL, type SiteDetail } from "@/lib/sites";

const ROWS = [
  ["dist_natura2000_km", "Natura 2000"],
  ["dist_nature_reserve_km", "Rezerwat przyrody"],
  ["dist_national_park_km", "Park narodowy"],
  ["dist_landscape_park_km", "Park krajobrazowy (bez otuliny)"],
] as const;

/**
 * Distance to the nearest protected nature area of each kind (TAK question 4.4). Information only: it does
 * not change the score. A missing row is an area that may lie abroad (the GDOŚ layers stop at the border).
 * Hidden for sites stored before the facts existed.
 */
export function NatureDistances({ features }: { features: SiteDetail["features"] }) {
  const facts = ROWS.map(([key, label]) => [label, features[key]] as const);
  const first = facts.map(([, fact]) => fact).find((fact) => typeof fact?.value === "number");
  if (!first) return null;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="nature-title" data-testid="nature-distances">
      <h2 id="nature-title" className="text-base font-semibold">
        Odległość od form ochrony przyrody
      </h2>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        {facts.map(([label, fact]) => (
          <div key={label} className="contents">
            <dt>{label}</dt>
            <dd className="text-right font-medium tabular-nums">
              {fact && typeof fact.value === "number"
                ? fact.value === 0
                  ? "0 km (teren w obszarze)"
                  : formatKm(fact.value)
                : "brak danych"}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-xs text-muted-foreground">
        Odległość w linii prostej do najbliższego obszaru. Tylko informacja, nie wpływa na wynik. „Brak danych”:
        najbliższy obszar może leżeć za granicą, a dane GDOŚ obejmują tylko Polskę. Korytarze ekologiczne nie są
        jeszcze wczytane. Źródło: {first.source_id}
        {first.as_of ? `, ${formatDate(first.as_of)}` : ""} ({CONFIDENCE_LABEL[first.confidence].toLowerCase()}).
      </p>
    </section>
  );
}
