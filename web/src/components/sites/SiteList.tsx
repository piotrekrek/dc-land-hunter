import { useQuery } from "@tanstack/react-query";
import { Info, LoaderCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { api, unwrap } from "@/api/client";
import { PageScroll } from "@/components/PageScroll";
import { RailSite } from "@/components/site/RailSite";
import { SiteFilterBar } from "@/components/sites/SiteFilterBar";
import { Button } from "@/components/ui/button";
import { useAreas } from "@/lib/areas";
import { formatNumber } from "@/lib/format";
import { apiFilters, useSites } from "@/lib/siteQuery";
import {
  SITE_GROUPS,
  clearFilters,
  countActiveFilters,
  describeFilters,
  parseFilters,
  resultCount,
  toParams,
  uniqueBySiteId,
  type SiteFilters,
  type SiteSummary,
} from "@/lib/sites";
import { railRowClass } from "@/lib/railRow";
import { cn } from "@/lib/utils";

interface RowProps {
  site: SiteSummary;
  profile: SiteFilters["profile"];
  selected: boolean;
  /** The pointer is on this site on the map. */
  hovered: boolean;
  onSelect: (site: SiteSummary) => void;
  onHover: (site: SiteSummary | null) => void;
}

function SiteRow({ site, profile, selected, hovered, onSelect, onHover }: RowProps) {
  const rowRef = useRef<HTMLLIElement>(null);
  // A site picked or hovered on the map brings its row into view; "nearest" leaves a row that is already visible where it is.
  useEffect(() => {
    if (selected) rowRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);
  useEffect(() => {
    if (hovered) rowRef.current?.scrollIntoView({ block: "nearest" });
  }, [hovered]);
  return (
    <li
      ref={rowRef}
      data-testid="site-row"
      data-hovered={hovered || undefined}
      onMouseEnter={() => onHover(site)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(site)}
      onBlur={() => onHover(null)}
    >
      <button type="button" aria-pressed={selected} onClick={() => onSelect(site)} className={cn(railRowClass(selected), hovered && !selected && "bg-rail-2")}>
        <RailSite site={site} current={selected} profile={profile} />
      </button>
    </li>
  );
}

/** "Szukaj w tym obszarze" (the box is on the map): the list follows the map. `bbox` is the map's visible box, null until the map has reported it. */
export interface ViewSearch {
  on: boolean;
  bbox: string | null;
  onChange: (on: boolean) => void;
}

/** The ranked list of candidate sites. Filter state is kept in the URL (brief 8.1). */
export function SiteList({
  selectedId = null,
  hoveredId = null,
  viewSearch,
  onSelect,
  onHover = () => {},
  onAreaResults,
  areaAlreadyFramed = false,
}: {
  selectedId?: string | null;
  /** The site under the pointer on the map. */
  hoveredId?: string | null;
  viewSearch?: ViewSearch;
  onSelect: (site: SiteSummary) => void;
  /** The pointer entered a row (the site) or left it (null). */
  onHover?: (site: SiteSummary | null) => void;
  /** A voivodeship or powiat was picked: the first page's points, once per pick, so the map can frame them. */
  onAreaResults?: (points: { lon: number; lat: number }[]) => void;
  /** Coming back to the list: the map is where the user left it, so the area in the URL is not framed again. */
  areaAlreadyFramed?: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const [noteOpen, setNoteOpen] = useState(false);
  const filters = useMemo(() => parseFilters(params), [params]);
  const searchInView = viewSearch?.on === true;
  // While the map has not reported its box yet, the list waits instead of showing every site as "in view".
  const bbox = searchInView ? viewSearch.bbox : null;
  const waitingForMap = searchInView && bbox === null;

  const sites = useSites(filters, bbox, !waitingForMap);

  // "w widoku: N z <all>": the same filters without the box, one row asked for, only while the box is on.
  const everywhere = useQuery({
    queryKey: ["sites-total", filters],
    enabled: searchInView,
    queryFn: () =>
      unwrap(
        api.GET("/api/sites", {
          params: {
            query: {
              ...apiFilters(filters),
              limit: 1,
            },
          },
        }),
      ),
    select: (page) => page.total,
  });

  // Frame the map on the picked area once its first page arrives. Not while "Szukaj w tym obszarze" is on: the
  // map's box is then the filter, and moving it would refetch the list in a loop.
  const areaKey = filters.powiat || filters.voivodeship;
  const framedFor = useRef(areaAlreadyFramed ? areaKey : "");
  const firstPage = sites.data?.pages[0];
  useEffect(() => {
    if (!areaKey) framedFor.current = "";
    if (!onAreaResults || searchInView || !areaKey || !firstPage || framedFor.current === areaKey) return;
    framedFor.current = areaKey;
    onAreaResults(firstPage.items.map((s) => ({ lon: s.lon, lat: s.lat })));
  }, [areaKey, firstPage, searchInView, onAreaResults]);

  const items = uniqueBySiteId(sites.data?.pages.flatMap((p) => p.items) ?? []);
  const total = sites.data?.pages[0]?.total ?? 0;

  // A site picked on the map is often on a page the list has not loaded, or outside the filters. Fetch it (the site
  // card's query, so it is shared) and pin it as the first row, selected, until another site is picked.
  const missingId = selectedId && sites.data && !items.some((s) => s.site_id === selectedId) ? selectedId : null;
  const picked = useQuery({
    queryKey: ["site", missingId],
    enabled: missingId !== null,
    retry: false,
    queryFn: () => unwrap(api.GET("/api/sites/{site_id}", { params: { path: { site_id: missingId! } } })),
  });
  const pinned: SiteSummary | null = missingId && picked.data?.site_id === missingId ? picked.data : null;
  const rows = pinned ? [pinned, ...items] : items;

  const update = (next: SiteFilters) => {
    setParams(toParams(next), { replace: true });
  };

  const voivodeships = useAreas("wojewodztwo");
  const powiats = useAreas("powiat");
  const areaName = (filters.powiat ? powiats : voivodeships).find((a) => a.teryt === areaKey)?.name;
  const summary = describeFilters(filters, areaName);

  const groups = sites.data?.pages[0]?.groups;
  // The picked verdict has no sites, but another one does: say so instead of an unexplained empty list.
  const other = groups && SITE_GROUPS.find((g) => g.value !== filters.group && groups[g.value] > 0);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between px-5 pb-1 pt-4">
        <h1 className="text-2xl font-semibold tracking-tight">Lokalizacje</h1>
        <button
          type="button"
          aria-expanded={noteOpen}
          aria-label="Jak czytać moc i punktację"
          onClick={() => setNoteOpen(!noteOpen)}
          className="-mr-2 grid size-8 shrink-0 place-items-center rounded text-rail-muted hover:text-rail-foreground"
        >
          <Info className="size-4" aria-hidden />
        </button>
      </div>
      {noteOpen && (
        <p className="px-5 pb-3 text-[13px] text-rail-muted">
          Liczba przy lokalizacji to punkty na 100. „Rokujące” mają ocenę „Warto” albo „Warunkowo” w wybranym profilu, a bez profilu w DC budowanym lub
          kontenerowym. Moc to szacunek na podstawie powierzchni. Punktacja nie jest obietnicą przyłączenia: pokazuje, jak mocno lokalizacja pasuje do
          profilu i jakich danych jeszcze brakuje.
        </p>
      )}
      <SiteFilterBar filters={filters} counts={groups} onChange={update} />
      {/* One line at any width: the count and the button keep their size, the summary is cut with "…". */}
      <div className="flex min-h-3 items-center gap-2 whitespace-nowrap px-5 text-[13px] text-rail-muted">
        <p aria-live="polite" className={bbox ? "shrink-0 font-semibold text-rail-foreground" : "sr-only"}>
          {sites.data && (bbox ? <>W widoku: {formatNumber(total, 0)} z {everywhere.data === undefined ? "…" : formatNumber(everywhere.data, 0)}</> : resultCount(total))}
        </p>
        <p className="min-w-0 flex-1 truncate" title={summary} data-testid="filter-summary">
          {summary}
        </p>
        {(countActiveFilters(filters) > 0 || searchInView) && (
          <Button
            variant="ghost"
            size="sm"
            className="my-1.5 -mr-2 px-2 text-rail-foreground underline underline-offset-2 hover:bg-rail-2"
            aria-label="Wyczyść filtry"
            onClick={() => {
              update(clearFilters(filters));
              if (searchInView) viewSearch.onChange(false);
            }}
          >
            Wyczyść
          </Button>
        )}
      </div>
      {(sites.isPending || waitingForMap) && (
        <p className="flex items-center gap-2 px-5 py-3 text-sm text-rail-muted" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> Wczytuję lokalizacje…
        </p>
      )}
      {sites.isError && (
        <p role="alert" className="px-5 py-3 text-sm">
          Nie udało się wczytać lokalizacji.
        </p>
      )}
      {sites.data && total === 0 && (
        <div className="px-5 py-3 text-sm">
          <p className="font-semibold">{bbox ? "Brak lokalizacji w tym obszarze" : "Brak lokalizacji dla tych filtrów"}</p>
          <p className="mt-1 text-rail-muted">
            {bbox
              ? "W widocznej części mapy nie ma lokalizacji pasujących do filtrów. Przesuń lub oddal mapę albo wyłącz na niej „Szukaj w tym obszarze”."
              : "Żadna lokalizacja nie pasuje do bieżących filtrów. Poszerz filtry albo wybierz inną ocenę."}
          </p>
          {other && (
            <button type="button" className="mt-2 py-1 font-medium underline underline-offset-2" onClick={() => update({ ...filters, group: other.value })}>
              Pokaż: {other.label} ({formatNumber(groups[other.value], 0)})
            </button>
          )}
        </div>
      )}
      {sites.data && (total > 0 || pinned) && (
        <PageScroll label="Wyniki" className="min-h-0 flex-1 pb-4">
          <ul aria-label="Ranking lokalizacji">
            {rows.map((site) => (
              <SiteRow
                key={site.site_id}
                site={site}
                profile={filters.profile}
                selected={site.site_id === selectedId}
                hovered={site.site_id === hoveredId}
                onSelect={onSelect}
                onHover={onHover}
              />
            ))}
          </ul>
          {sites.hasNextPage && (
            <div className="px-5 pt-3">
              <Button
                variant="ghost"
                size="sm"
                className="w-full border border-rail-muted/40 hover:bg-rail-2"
                onClick={() => void sites.fetchNextPage()}
                disabled={sites.isFetchingNextPage}
              >
                Pokaż więcej ({items.length} z {formatNumber(total, 0)})
              </Button>
            </div>
          )}
        </PageScroll>
      )}
    </div>
  );
}
