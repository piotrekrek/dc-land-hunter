import { scalePosition, shortKm, surroundings, type Place } from "@/lib/surroundings";
import type { SiteDetail } from "@/lib/sites";
import { sourceLabel } from "@/lib/sources";
import { cn } from "@/lib/utils";

const GRID = "grid grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)_auto] items-center gap-x-3 sm:grid-cols-[190px_minmax(0,1fr)_auto]";
const DOT: Record<Place["kind"], string> = {
  grid: "rounded-full bg-accent",
  pse: "border-[2.5px] border-accent bg-surface",
  access: "rounded-full bg-accent",
  sensitive: "rounded-full bg-muted-foreground",
};
const TICKS = [
  [0.1, "100 m"],
  [1, "1 km"],
  [10, "10 km"],
  [100, "100 km"],
] as const;
const SOURCED = ["dist_line110_km", "dist_public_road_m", "dist_telecom_node_km", "dist_natura2000_km", "dist_big_city_km"];

/** "Okolica": every distance of the card on one logarithmic scale, so near and far read at a glance. */
export function Surroundings({ site }: { site: Pick<SiteDetail, "features" | "nearby_grid"> }) {
  const groups = surroundings(site);
  if (groups.length === 0) return null;
  const sources = [...new Set(SOURCED.flatMap((key) => (site.features[key]?.source_id ? [sourceLabel(site.features[key].source_id)] : [])))];
  return (
    <section aria-labelledby="surroundings-title" className="mt-7" data-testid="surroundings">
      <h2 id="surroundings-title" className="text-lg font-semibold tracking-tight">
        Okolica
      </h2>
      {groups.map((group) => (
        <div key={group.title}>
          <h3 className="mt-3 text-sm font-semibold">{group.title}</h3>
          <ul>
            {group.places.map((p) => (
              <li key={p.label} className={cn(GRID, "min-h-[30px] text-sm")}>
                <span>{p.label}</span>
                <span className="relative h-px bg-border" aria-hidden>
                  {p.km !== null && <span className={cn("absolute top-1/2 size-3 -translate-1/2", DOT[p.kind])} style={{ left: `${scalePosition(p.km)}%` }} />}
                </span>
                <span className={cn("min-w-[52px] text-right tabular-nums", p.km === null ? "text-muted-foreground" : "font-medium")}>
                  {p.note ?? (p.km === null ? "brak danych" : shortKm(p.km))}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <div className={cn(GRID, "text-xs text-muted-foreground")} aria-hidden>
        <span />
        <span className="relative h-5">
          {TICKS.map(([km, label], i) => (
            <span
              key={label}
              className={cn("absolute top-1 whitespace-nowrap", i === 0 ? "" : i === TICKS.length - 1 ? "-translate-x-full" : "-translate-x-1/2 max-sm:hidden xl:max-2xl:hidden")}
              style={{ left: `${scalePosition(km)}%` }}
            >
              {label}
            </span>
          ))}
        </span>
        <span className="min-w-[52px]" />
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Odległości w linii prostej, w większości szacunek. Kwadrat to stacja PSE.
        {sources.length > 0 && ` Źródła: ${sources.join(", ")}.`} „Brak danych” przy przyrodzie: najbliższy obszar może leżeć za granicą.
      </p>
    </section>
  );
}
