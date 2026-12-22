import { Protokol } from "@/components/site/Protokol";
import { formatDate, formatNumber } from "@/lib/format";
import { CATEGORY_LABEL, type SiteDetail } from "@/lib/sites";
import { shortKm } from "@/lib/surroundings";

/** The score as one bar per category and the risks in one line; every criterion with its source is a tap away. */
export function ScoreSummary({ site }: { site: SiteDetail }) {
  const categories = site.categories.filter((c) => c.max_points > 0);
  const widest = Math.max(...categories.map((c) => c.max_points), 1);
  const risks = site.items.filter((i) => i.category === "penalty");
  const hits = risks.filter((i) => i.points < 0);
  const unknown = risks.filter((i) => i.confidence === "missing" && i.points >= 0).length;
  const clear = risks.length - hits.length - unknown;
  const penalty = hits.reduce((sum, i) => sum + i.points, 0);
  const riskLine = [
    hits.length > 0 && hits.map((i) => i.label_pl).join(", "),
    clear > 0 && `sprawdzone bez uwag: ${clear}`,
    unknown > 0 && `bez danych: ${unknown}`,
  ].filter(Boolean);

  // Sites searched before stations had classes were scored on the nearest station, whoever owns it.
  const scoredGpz = site.features.dist_gpz110_km?.value;
  const operatorGpz = site.nearby_grid?.operator_gpz_km;
  const staleGpz =
    site.features.dist_gpz110_operator_km === undefined &&
    typeof scoredGpz === "number" &&
    typeof operatorGpz === "number" &&
    operatorGpz - scoredGpz > 0.5;

  return (
    <div data-testid="score-summary">
      <ul className="text-sm">
        {categories.map((c) => (
          <li key={c.category} className="grid grid-cols-[minmax(0,130px)_minmax(0,1fr)_auto] items-center gap-3 border-t py-2.5 first:border-t-0 sm:grid-cols-[170px_minmax(0,1fr)_90px]">
            <span className="font-medium">{CATEGORY_LABEL[c.category] ?? c.category}</span>
            <span className="block h-2.5 bg-range" style={{ width: `${(c.max_points / widest) * 100}%` }} aria-hidden>
              <span className="block h-full bg-accent" style={{ width: `${Math.max(0, Math.min(100, (c.points / c.max_points) * 100))}%` }} />
            </span>
            <span className="text-right whitespace-nowrap tabular-nums">
              <b className="font-semibold">{formatNumber(c.points, 0)}</b> <span className="text-muted-foreground">z {formatNumber(c.max_points, 0)} pkt</span>
            </span>
          </li>
        ))}
        {risks.length > 0 && (
          <li className="grid grid-cols-[minmax(0,130px)_minmax(0,1fr)_auto] gap-3 border-t py-2.5 sm:grid-cols-[170px_minmax(0,1fr)_90px]" data-testid="risks">
            <span className="font-medium">Ryzyka</span>
            <span className={penalty < 0 ? "text-bad" : "text-muted-foreground"}>{riskLine.join("; ")}</span>
            <span className="text-right whitespace-nowrap tabular-nums">
              <b className="font-semibold">{formatNumber(penalty, 0)}</b> <span className="text-muted-foreground">pkt</span>
            </span>
          </li>
        )}
      </ul>
      {staleGpz && (
        <p className="mt-2 rounded-md bg-warn-soft p-3 text-sm" data-testid="stale-gpz">
          Ocena z {formatDate(site.scored_at)} liczyła odległość do najbliższej stacji 110 kV ({shortKm(scoredGpz)}), nie wiedząc, czyja to stacja. Według
          obecnej listy najbliższy GPZ operatora jest {shortKm(operatorGpz)} stąd.
        </p>
      )}
      <details className="mt-3 border-t pt-3">
        <summary className="cursor-pointer text-sm font-medium text-accent">Wszystkie kryteria i źródła</summary>
        <p className="mt-2 mb-3 text-sm text-muted-foreground">„Brak danych” oznacza, że danych jeszcze nie sprawdzono, a nie że lokalizacja jest zła.</p>
        <Protokol site={site} />
      </details>
    </div>
  );
}
