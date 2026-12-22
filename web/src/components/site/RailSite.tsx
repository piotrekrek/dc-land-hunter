import { formatNumber } from "@/lib/format";
import { siteGroup, siteTitle, type SiteFilters, type SiteSummary } from "@/lib/sites";
import { cn } from "@/lib/utils";

/** What a row says about a site, on "Mapa i lista" and beside the site card: where, how big, how many points. */
export function RailSite({ site, current, profile }: { site: SiteSummary; current: boolean; profile: SiteFilters["profile"] }) {
  const good = siteGroup(site, profile) === "promising";
  return (
    <>
      <span className="min-w-0">
        <span className="block truncate font-semibold">{siteTitle(site)}</span>
        <span className={cn("block truncate text-[13px]", current ? "text-muted-foreground" : "text-rail-muted")}>
          {site.voivodeship ?? "poza granicami województw"}
          {site.excluded && ", wykluczona"}
        </span>
      </span>
      <span className={cn("text-xl font-semibold tabular-nums", good ? (current ? "text-warn" : "text-rail-count") : current ? "text-muted-foreground" : "text-rail-muted")}>
        {formatNumber(site.score, 0)}
        <span className="sr-only"> punktów{good ? ", rokująca" : ""}</span>
      </span>
    </>
  );
}
