import { LoaderCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useAreas } from "@/lib/areas";
import { formatNumber } from "@/lib/format";
import { loadHomeView } from "@/lib/homeView";
import { useSites } from "@/lib/siteQuery";
import { PROFILE_OPTIONS, describeFilters, parseFilters, resultCount, siteTitle, uniqueBySiteId, type SiteFilters, type SiteSummary, type SortKey } from "@/lib/sites";
import { cn } from "@/lib/utils";

const ORDER: Record<SortKey, string> = {
  score: "od najwyższej punktacji",
  upside: "od największego potencjału",
  completeness: "od najpełniejszych danych",
  area: "od największej powierzchni",
  mw: "od największej mocy",
};

/** Worth a call in the picked profile, or in either data-centre profile when none is picked. */
function promising(site: SiteSummary, profile: SiteFilters["profile"]): boolean {
  const verdicts = site.profile_categories ?? {};
  return (profile ? [verdicts[profile]] : [verdicts.built, verdicts.container]).some((v) => v === "green" || v === "yellow");
}

function Row({ site, current, profile, onPick }: { site: SiteSummary; current: boolean; profile: SiteFilters["profile"]; onPick: () => void }) {
  const row = useRef<HTMLLIElement>(null);
  // Keeps the open site in sight; "nearest" does not move a list that already shows it.
  useEffect(() => {
    if (current) row.current?.scrollIntoView({ block: "nearest" });
  }, [current]);
  const good = promising(site, profile);
  return (
    <li ref={row}>
      <Link
        to={`/lokalizacje/${encodeURIComponent(site.site_id)}`}
        onClick={onPick}
        aria-current={current ? "page" : undefined}
        data-testid="rail-site"
        className={cn("flex items-center justify-between gap-3 px-5 py-2.5 focus-visible:outline-offset-[-2px]", current ? "bg-surface text-foreground" : "hover:bg-rail-2")}
      >
        <span className="min-w-0">
          <span className="block truncate font-semibold">{siteTitle(site)}</span>
          <span className={cn("block truncate text-[13px]", current ? "text-muted-foreground" : "text-rail-muted")}>{site.voivodeship ?? "poza granicami województw"}</span>
        </span>
        <span className={cn("text-xl font-semibold tabular-nums", good ? (current ? "text-warn" : "text-rail-count") : current ? "text-muted-foreground" : "text-rail-muted")}>
          {formatNumber(site.score, 0)}
          <span className="sr-only"> punktów{good ? ", rokująca" : ""}</span>
        </span>
      </Link>
    </li>
  );
}

/**
 * The list beside the site card: the same sites in the same order as "Mapa i lista" was left with, so the user can go
 * from one card to the next. A card opened from a link gets the default list, with its site pinned on top.
 */
export function SiteRail({ siteId, site }: { siteId: string; site?: SiteSummary }) {
  const [view] = useState(loadHomeView);
  const [open, setOpen] = useState(false); // phones only
  const filters = useMemo(() => parseFilters(new URLSearchParams(view?.search)), [view]);
  const bbox = view?.searchInView ? view.bbox : null;
  const sites = useSites(filters, bbox);
  const items = uniqueBySiteId(sites.data?.pages.flatMap((p) => p.items) ?? []);
  const total = sites.data?.pages[0]?.total;
  const index = items.findIndex((s) => s.site_id === siteId);
  const rows = index < 0 && sites.data && site ? [site, ...items] : items;

  const voivodeships = useAreas("wojewodztwo");
  const powiats = useAreas("powiat");
  const area = filters.powiat ? powiats.find((a) => a.teryt === filters.powiat) : voivodeships.find((a) => a.teryt === filters.voivodeship);
  const profile = filters.profile && PROFILE_OPTIONS.find((o) => o.value === filters.profile)?.label;
  const summary = [profile && `profil ${profile}`, describeFilters(filters, area?.name), bbox && "w widoku mapy", ORDER[filters.sort]].filter(Boolean).join(", ");
  const toMap = { to: { pathname: "/", search: view?.search }, state: { restore: true } };

  return (
    <>
      <div className="flex shrink-0 items-center justify-between bg-rail px-4 py-1.5 text-rail-foreground lg:hidden">
        <span className="text-sm">{index >= 0 ? `${index + 1}. na liście` : "Spoza listy"}</span>
        <button type="button" className="py-2 font-semibold" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Zamknij listę" : "Zmień lokalizację"}
        </button>
      </div>
      <aside
        aria-label="Lista lokalizacji"
        className={cn(
          "min-h-0 flex-col bg-rail text-rail-foreground lg:static lg:flex lg:w-[300px] lg:shrink-0",
          open ? "absolute inset-x-0 bottom-0 top-[52px] z-30 flex" : "hidden",
        )}
      >
        <div className="px-5 pb-3 pt-5">
          <p className="text-2xl font-semibold tracking-tight">Lokalizacje</p>
          <p className="mt-1 text-sm text-rail-muted" data-testid="rail-summary">
            {total !== undefined && `${resultCount(total)}, `}
            {summary}
          </p>
          <Link {...toMap} className="mt-2 inline-block text-sm underline underline-offset-2">
            Zmień filtry na mapie
          </Link>
        </div>
        {sites.isPending && (
          <p role="status" className="flex items-center gap-2 px-5 py-3 text-sm text-rail-muted">
            <LoaderCircle className="size-4 animate-spin" aria-hidden /> Wczytuję listę…
          </p>
        )}
        {sites.isError && (
          <p role="alert" className="px-5 py-3 text-sm">
            Nie udało się wczytać listy.
          </p>
        )}
        <ul className="min-h-0 flex-1 overflow-y-auto pb-4">
          {rows.map((s) => (
            <Row key={s.site_id} site={s} current={s.site_id === siteId} profile={filters.profile} onPick={() => setOpen(false)} />
          ))}
          {sites.hasNextPage && (
            <li className="px-5 pt-3">
              <Button
                variant="ghost"
                size="sm"
                className="w-full border border-rail-muted/40 hover:bg-rail-2"
                disabled={sites.isFetchingNextPage}
                onClick={() => void sites.fetchNextPage()}
              >
                Pokaż więcej ({items.length} z {total})
              </Button>
            </li>
          )}
        </ul>
      </aside>
    </>
  );
}
