import { List, Map as MapIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useLocation, useNavigationType, useSearchParams } from "react-router";

import { MapView } from "@/components/map/MapView";
import { SiteList } from "@/components/sites/SiteList";
import { Button } from "@/components/ui/button";
import { loadHomeView, saveHomeView, type Camera, type HomeView } from "@/lib/homeView";
import { focusFromParams, type MapFocus } from "@/lib/sites";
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

const VIEWS = [
  { view: "list", label: "Lista", icon: List },
  { view: "map", label: "Mapa", icon: MapIcon },
] as const;

/** "Mapa i lista": ranked list on the left, map on the right; a list/map toggle on phones. */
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

  // Picking a site flies the map to it; on a phone the map is a separate view, so switch to it.
  const select = (site: { site_id: string; lon: number; lat: number }) => {
    setFocus({ siteId: site.site_id, lon: site.lon, lat: site.lat });
    setMobileView("map");
  };

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="border-b bg-surface px-3 py-2 lg:hidden">
        <div className="inline-flex overflow-hidden rounded-md border" role="group" aria-label="Widok">
          {VIEWS.map(({ view, label, icon: Icon }) => (
            <Button
              key={view}
              variant="ghost"
              aria-pressed={mobileView === view}
              className={cn("rounded-none px-3.5 focus-visible:-outline-offset-2", mobileView === view && "bg-accent-soft text-accent-soft-foreground hover:bg-accent-soft")}
              onClick={() => setMobileView(view)}
            >
              <Icon /> {label}
            </Button>
          ))}
        </div>
      </div>

      <section
        aria-label="Lista lokalizacji"
        className={cn(
          "flex min-h-0 flex-col border-r bg-surface lg:flex lg:w-[400px] lg:shrink-0",
          mobileView === "list" ? "flex flex-1 lg:flex-none" : "hidden",
        )}
      >
        {/* The nav already says where the user is; the heading stays for screen readers. */}
        <h1 className="sr-only">Lokalizacje</h1>
        <SiteList
          selectedId={focus?.siteId}
          hoveredId={hover?.siteId}
          viewSearch={{ on: searchInView, bbox, onChange: setSearchInView }}
          onSelect={select}
          onHover={(site) => setHover(site && { siteId: site.site_id, lon: site.lon, lat: site.lat })}
          onAreaResults={setFrame}
          areaAlreadyFramed={restored !== null && (restored.camera !== null || restored.focus !== null)}
        />
      </section>

      <section aria-label="Mapa" className={cn("relative min-h-0 flex-1 lg:block", mobileView === "map" ? "block" : "hidden")}>
        <MapView focus={focus} hover={hover} onSiteClick={setFocus} onSiteHover={setHover} onViewChange={viewChanged} frame={frame} initialCamera={restored?.camera} />
        {/* On a phone the top of the map belongs to "Warstwy mapy" and the zoom buttons, so the box sits at the bottom. */}
        <label className="absolute bottom-20 left-1/2 flex h-9 -translate-x-1/2 cursor-pointer items-center gap-2 whitespace-nowrap rounded-full border bg-surface px-4 text-sm font-medium shadow-sm lg:top-3 lg:bottom-auto">
          <input type="checkbox" className="accent-[var(--accent)]" checked={searchInView} onChange={(e) => setSearchInView(e.target.checked)} />
          Szukaj w tym obszarze
        </label>
      </section>
    </div>
  );
}
