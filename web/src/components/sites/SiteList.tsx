import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Info, MapPinned, LoaderCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api, unwrap } from "@/api/client";
import { EmptyState } from "@/components/EmptyState";
import { mapsUrl } from "@/components/map/popup";
import { PageScroll } from "@/components/PageScroll";
import { ScoreBadge } from "@/components/sites/ScoreBadge";
import { SiteFilterBar } from "@/components/sites/SiteFilterBar";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAreas } from "@/lib/areas";
import { formatHa, formatMW } from "@/lib/format";
import { cn } from "@/lib/utils";
import {
  PROFILE_OPTIONS,
  clearFilters,
  countActiveFilters,
  describeFilters,
  parseFilters,
  placeLine,
  resultCount,
  toParams,
  uniqueBySiteId,
  type SiteFilters,
  type SiteSummary,
} from "@/lib/sites";

const PAGE = 50; // the API accepts up to 200 per request; each page starts at the cursor the last one returned
const GRID_BADGE: Record<SiteSummary["grid_badge"], BadgeProps["variant"]> = {
  "Opublikowana moc": "ok",
  "Bliskość sieci": "accent",
  "Brak danych": "neutral",
};

const PROFILE_BADGE = {
  green: { variant: "ok", word: "Warto" },
  yellow: { variant: "warn", word: "Warunkowo" },
  red: { variant: "bad", word: "Odpada" },
  manual: { variant: "neutral", word: "Do weryfikacji" },
} as const satisfies Record<string, { variant: BadgeProps["variant"]; word: string }>;

interface RowProps {
  site: SiteSummary;
  profile: SiteFilters["profile"];
  selected: boolean;
  /** The pointer is on this site's polygon on the map. */
  hovered: boolean;
  onSelect: (site: SiteSummary) => void;
  onHover: (site: SiteSummary | null) => void;
}

function SiteRow({ site, profile, selected, hovered, onSelect, onHover }: RowProps) {
  const category = profile ? site.profile_categories?.[profile] : undefined;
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
      className={cn("rounded-md", selected || hovered ? "bg-surface-2" : "hover:bg-surface-2")}
      onMouseEnter={() => onHover(site)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(site)}
      onBlur={() => onHover(null)}
    >
      <button
        type="button"
        aria-pressed={selected}
        onClick={() => onSelect(site)}
        className="flex w-full gap-3 rounded-md p-3 text-left focus-visible:outline-2 focus-visible:outline-accent"
      >
        <ScoreBadge score={site.score} excluded={site.excluded} />
        <span className="block min-w-0 flex-1">
          <span className="block font-medium">
            {formatMW(site.project_mw)} · {formatHa(site.area_ha)}
          </span>
          {placeLine(site) && <span className="block text-xs text-muted-foreground">{placeLine(site)}</span>}
          <span className="mt-1 flex flex-wrap gap-1.5">
            <Badge variant={GRID_BADGE[site.grid_badge]}>{site.grid_badge}</Badge>
            {category && (
              <Badge variant={PROFILE_BADGE[category].variant} data-testid="profile-badge">
                {PROFILE_OPTIONS.find((o) => o.value === profile)?.label}: {PROFILE_BADGE[category].word}
              </Badge>
            )}
            {site.excluded && <Badge variant="bad">Wykluczona</Badge>}
            {site.large_campus && <Badge variant="accent">Duży kampus</Badge>}
            {site.split_suggested && <Badge variant="warn">Do podziału</Badge>}
          </span>
        </span>
      </button>
      {/* Aligned with the text column: p-3 (12) + score badge (48) + gap (12) = 72px. */}
      {/* py-3 with -my-3 makes each link a 44px tap target without changing the row's height. */}
      <div className="flex gap-4 pb-3 pl-[72px]">
        <Link
          to={`/lokalizacje/${encodeURIComponent(site.site_id)}`}
          className="-my-3 py-3 text-sm text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
        >
          Więcej informacji
        </Link>
        <a
          href={mapsUrl(site.lon, site.lat)}
          target="_blank"
          rel="noopener noreferrer"
          className="-my-3 py-3 text-sm text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
        >
          Mapy Google
        </a>
      </div>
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

  // Filters and the box change the key, which starts again from the first page. Pages follow a keyset cursor,
  // so a scoring run between two requests cannot shift rows into or out of the next page.
  const sites = useInfiniteQuery({
    queryKey: ["sites", filters, bbox],
    enabled: !waitingForMap,
    // Panning keeps the previous rows on screen until the new box answers, so the list does not blink.
    placeholderData: bbox ? keepPreviousData : undefined,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/sites", {
          params: {
            query: {
              sort: filters.sort,
              min_mw: filters.minMw,
              min_ha: filters.minHa,
              include_excluded: filters.includeExcluded,
              voivodeship: filters.voivodeship || undefined,
              powiat: filters.powiat || undefined,
              profile: filters.profile || undefined,
              hide_red: filters.hideRed || undefined,
              bbox: bbox ?? undefined,
              grid_badge: filters.gridBadge || undefined,
              large_campus: filters.largeCampus || undefined,
              split_suggested: filters.splitSuggested || undefined,
              frozen_gmina: filters.frozenGmina || undefined,
              max_node_km: filters.maxNodeKm ?? undefined,
              limit: PAGE,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

  // "w widoku: N z <all>": the same filters without the box, one row asked for, only while the box is on.
  const everywhere = useQuery({
    queryKey: ["sites-total", filters],
    enabled: searchInView,
    queryFn: () =>
      unwrap(
        api.GET("/api/sites", {
          params: {
            query: {
              min_mw: filters.minMw,
              min_ha: filters.minHa,
              include_excluded: filters.includeExcluded,
              voivodeship: filters.voivodeship || undefined,
              powiat: filters.powiat || undefined,
              profile: filters.profile || undefined,
              hide_red: filters.hideRed || undefined,
              grid_badge: filters.gridBadge || undefined,
              large_campus: filters.largeCampus || undefined,
              split_suggested: filters.splitSuggested || undefined,
              frozen_gmina: filters.frozenGmina || undefined,
              max_node_km: filters.maxNodeKm ?? undefined,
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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="border-b">
        <SiteFilterBar filters={filters} total={sites.data?.pages[0]?.total} onChange={update} />
        {/* One line at any width: the count, the note and the button keep their size, the summary is cut with "…". */}
        <div className="flex min-h-11 items-center gap-2 whitespace-nowrap px-3 text-sm">
          <p aria-live="polite" className="shrink-0 font-semibold">
            {sites.data && (bbox ? <>W widoku: {total} z {everywhere.data ?? "…"}</> : resultCount(total))}
          </p>
          <button
            type="button"
            aria-expanded={noteOpen}
            aria-label="Jak czytać moc i wynik"
            onClick={() => setNoteOpen(!noteOpen)}
            className="shrink-0 rounded text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-accent"
          >
            <Info className="size-4" aria-hidden />
          </button>
          <p className="min-w-0 flex-1 truncate text-xs text-muted-foreground" title={summary} data-testid="filter-summary">
            {summary}
          </p>
          {(countActiveFilters(filters) > 0 || searchInView) && (
            <Button
              variant="ghost"
              size="sm"
              className="-mr-2 px-2 text-accent"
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
        {noteOpen && (
          <p className="px-3 pb-3 text-xs text-muted-foreground">
            Moc to szacunek na podstawie powierzchni. Wynik nie jest obietnicą przyłączenia: pokazuje, jak mocno lokalizacja pasuje do profilu i
            jakie dane jeszcze brakują.
          </p>
        )}
      </div>
      {(sites.isPending || waitingForMap) && (
        <p className="flex items-center gap-2 p-4 text-sm text-muted-foreground" role="status">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> Wczytuję lokalizacje…
        </p>
      )}
      {sites.isError && (
        <p role="alert" className="p-4 text-sm text-bad">
          Nie udało się wczytać lokalizacji.
        </p>
      )}
      {sites.data && total === 0 && bbox && (
        <EmptyState icon={MapPinned} title="Brak lokalizacji w tym obszarze">
          W widocznej części mapy nie ma lokalizacji pasujących do filtrów. Przesuń lub oddal mapę albo wyłącz na niej „Szukaj w tym obszarze”.
        </EmptyState>
      )}
      {sites.data && total === 0 && !bbox && (
        <EmptyState icon={MapPinned} title="Brak lokalizacji dla tych filtrów">
          Żadna lokalizacja nie pasuje do bieżących filtrów. Poszerz filtry albo pokaż wykluczone lokalizacje.
        </EmptyState>
      )}
      {sites.data && (total > 0 || pinned) && (
        <PageScroll label="Wyniki" className="min-h-0 flex-1">
          <ul className="flex flex-col gap-1 p-2" aria-label="Ranking lokalizacji">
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
            <div className="p-3">
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                onClick={() => void sites.fetchNextPage()}
                disabled={sites.isFetchingNextPage}
              >
                Pokaż więcej ({items.length} z {total})
              </Button>
            </div>
          )}
        </PageScroll>
      )}
    </div>
  );
}
