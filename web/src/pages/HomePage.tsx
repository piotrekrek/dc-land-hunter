import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigationType, useSearchParams } from "react-router";

import { MapLegend } from "@/components/map/MapLegend";
import { MapView } from "@/components/map/MapView";
import { SiteList } from "@/components/sites/SiteList";
import { SitePanel } from "@/components/sites/SitePanel";
import { formatNumber } from "@/lib/format";
import { loadHomeView, saveHomeView, type Camera, type HomeView } from "@/lib/homeView";
import { tileQuery, useSites } from "@/lib/siteQuery";
import { focusFromParams, parseFilters, uniqueBySiteId, type MapFocus } from "@/lib/sites";
import { cn } from "@/lib/utils";

/**
 * The view to come back to, or null for a fresh start: only for the same filters, and never over a newly followed
 * link that names a point on the map.
 */
function useRestoredView(): HomeView | null {
  const location = useLocation();
  const navigationType = useNavigationType();
  const [restored] = useState(() => {
    const saved = loadHomeView();
    if (!saved || saved.search !== location.search) return null;
    const newLink = navigationType === "PUSH" && !(location.state as { restore?: boolean } | null)?.restore;
    return newLink && focusFromParams(new URLSearchParams(location.search)) ? null : saved;
  });
  return restored;
}

/**
 * "Mapa i lista": from the whole country to a few sites whose cards are worth opening. The ranked list, the picked
 * site and the map lie side by side; on a phone the list folds away behind a bar and the site lies under the map.
 */
export function HomePage() {
  // A link from "Stacje PSE" opens the map on a point: ?lat=..&lon=..&zoom=..&site=..
  const [params] = useSearchParams();
  const { search } = useLocation();
  const restored = useRestoredView();
  const [focus, setFocus] = useState<MapFocus | null>(() => {
    if (!restored) return focusFromParams(params);
    return restored.focus && { ...restored.focus, keepCamera: restored.camera !== null && !restored.focusIsNew };
  });
  const [mobileView, setMobileView] = useState<"list" | "map">(restored?.mobileView ?? (focus ? "map" : "list"));
  // The pointer is on a list row or on a site on the map; both sides outline that site.
  const [hover, setHover] = useState<MapFocus | null>(null);
  const [searchInView, setSearchInView] = useState(restored?.searchInView ?? false);
  const [bbox, setBbox] = useState<string | null>(null);
  const [frame, setFrame] = useState<{ lon: number; lat: number }[] | null>(null);

  useEffect(() => saveHomeView({ search, searchInView, mobileView }), [search, searchInView, mobileView]);
  useEffect(() => saveHomeView({ focus, focusIsNew: focus !== null && !focus.keepCamera }), [focus]);
  const viewChanged = useCallback((next: string, camera: Camera) => {
    setBbox(next);
    saveHomeView({ camera, bbox: next, focusIsNew: false });
  }, []);

  // Picking a site flies the map to it; on a phone the list folds away to show both.
  const select = (site: { site_id: string; lon: number; lat: number }) => {
    setFocus({ siteId: site.site_id, lon: site.lon, lat: site.lat });
    setMobileView("map");
  };

  const filters = useMemo(() => parseFilters(params), [params]);
  // The list's own query (shared), for the picked site's place in it.
  const listBbox = searchInView ? bbox : null;
  const pages = useSites(filters, listBbox, !searchInView || bbox !== null).data?.pages;
  const siteId = focus?.siteId || null;
  const place = siteId && pages ? uniqueBySiteId(pages.flatMap((p) => p.items)).findIndex((s) => s.site_id === siteId) + 1 : 0;
  const total = pages?.[0]?.total;
  const listOpen = mobileView === "list";
  const where = place > 0 && total !== undefined ? `${place}. z ${formatNumber(total, 0)} na liście` : siteId ? "Spoza listy" : "Mapa";

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="flex shrink-0 items-center justify-between bg-rail px-4 py-1.5 text-rail-foreground lg:hidden">
        <span className="text-sm">{listOpen ? "Lista" : where}</span>
        <button type="button" className="py-2 font-semibold" aria-expanded={listOpen} onClick={() => setMobileView(listOpen ? "map" : "list")}>
          {listOpen ? "Pokaż mapę" : siteId ? "Zmień lokalizację" : "Pokaż listę"}
        </button>
      </div>

      <section
        aria-label="Lista lokalizacji"
        className={cn("min-h-0 flex-col bg-rail text-rail-foreground lg:flex lg:w-[344px] lg:flex-none", listOpen ? "flex flex-1" : "hidden")}
      >
        <SiteList
          selectedId={siteId}
          hoveredId={hover?.siteId}
          viewSearch={{ on: searchInView, bbox, onChange: setSearchInView }}
          onSelect={select}
          onHover={(site) => setHover(site && { siteId: site.site_id, lon: site.lon, lat: site.lat })}
          onAreaResults={setFrame}
          areaAlreadyFramed={restored !== null && (restored.camera !== null || restored.focus !== null)}
        />
      </section>

      <div className={cn("min-h-0 min-w-0 flex-1 flex-col-reverse lg:flex lg:flex-row", listOpen ? "hidden" : "flex")}>
        {siteId && (
          <SitePanel
            siteId={siteId}
            onClose={() => setFocus(null)}
            className="relative min-h-0 border-t bg-surface max-lg:h-[55%] lg:w-[320px] lg:shrink-0 lg:border-r lg:border-t-0 xl:w-[400px]"
          />
        )}
        <section aria-label="Mapa" className="relative min-h-0 min-w-0 flex-1">
          <MapView
            focus={focus}
            hover={hover}
            onSiteClick={setFocus}
            onSiteHover={setHover}
            onViewChange={viewChanged}
            frame={frame}
            initialCamera={restored?.camera}
            siteQuery={tileQuery(filters)}
          />
          {/* On a narrow map the top belongs to "Warstwy mapy" and the zoom buttons, so the box sits at the bottom. */}
          <label className="absolute bottom-10 left-1/2 flex h-9 -translate-x-1/2 cursor-pointer items-center gap-2 whitespace-nowrap rounded-full border bg-surface px-4 text-sm font-medium shadow-sm xl:top-3 xl:bottom-auto">
            <input type="checkbox" className="accent-[var(--accent)]" checked={searchInView} onChange={(e) => setSearchInView(e.target.checked)} />
            Szukaj w tym obszarze
          </label>
          <MapLegend group={filters.group} />
        </section>
      </div>
    </div>
  );
}
