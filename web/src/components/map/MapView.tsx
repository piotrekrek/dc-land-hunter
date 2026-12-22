import maplibregl, { type StyleSpecification } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, unwrap } from "@/api/client";
import { proxyBasemapRequest } from "./basemap";
import { CoverageControls } from "./CoverageControls";
import { LayerControl } from "./LayerControl";
import {
  LAYER_GROUPS,
  LINE_LAYER_IDS,
  OWN_SOURCES,
  SITE_CLUSTER_ID,
  SITE_DOT_ID,
  SITE_FILL_ID,
  STATION_LAYER_IDS,
  addGridLayers,
  applyVisibility,
  setCoverageData,
  setSiteHighlight,
  setSiteHover,
  setSiteQuery,
  siteFocus,
  viewBbox,
  clusterZoomTarget,
} from "./layers";
import { coverageCollection, type CoverageItem, type CoverageLevel, type CoverageCollection } from "@/lib/coverage";
import { type Camera } from "@/lib/homeView";
import { type MapFocus } from "@/lib/sites";
import { useActiveTheme, type Theme } from "@/lib/theme";
import { linePopup, placePopup, renderPopup, stationPopup } from "./popup";

/** Free OSM-based vector basemaps (no API key). Overrides: VITE_BASEMAP_STYLE (dark), VITE_BASEMAP_STYLE_LIGHT (light). */
const BASEMAP_STYLES: Record<Theme, string> = {
  dark: import.meta.env.VITE_BASEMAP_STYLE || "https://tiles.openfreemap.org/styles/dark",
  light: import.meta.env.VITE_BASEMAP_STYLE_LIGHT || "https://tiles.openfreemap.org/styles/liberty",
};

/** Rough extent of the AOI (Poland west of the Vistula); replaced by the real AOI bounds in Phase 1. */
const AOI_BOUNDS: [[number, number], [number, number]] = [
  [14.1, 49.35],
  [21.4, 54.85],
];

const BASEMAP_TIMEOUT_MS = 8000;
// How long the "part of the basemap did not load" note stays after the last basemap error.
const BASEMAP_ISSUE_MS = 10_000;
/** A candidate site is 10 to 80 ha (about 0.3 to 1 km across); this zoom shows it with the grid a few km around it. */
const FOCUS_ZOOM = 12;
// Framing a picked area's results never zooms in further than this (a whole powiat stays in view).
const FRAME_MAX_ZOOM = 10;

/** Layers whose features are sites: a click picks the site. */
const SITE_LAYER_IDS: string[] = [SITE_DOT_ID, SITE_FILL_ID];
/**
 * Clickable layers, in priority order: a station wins over a line passing through it. A site's dot comes first: it is
 * drawn on top, and zoomed out some line passes under almost every dot.
 */
const CLICKABLE: string[] = [SITE_DOT_ID, ...STATION_LAYER_IDS, ...LINE_LAYER_IDS, SITE_FILL_ID];
/** Lines are thin, so a click within this many pixels counts as a hit. */
const HIT_PX = 6;

function featureAt(map: maplibregl.Map, point: { x: number; y: number }) {
  const layers = CLICKABLE.filter((id) => map.getLayer(id));
  if (!layers.length) return undefined;
  const box: [[number, number], [number, number]] = [
    [point.x - HIT_PX, point.y - HIT_PX],
    [point.x + HIT_PX, point.y + HIT_PX],
  ];
  const hits = map.queryRenderedFeatures(box, { layers: [...layers] });
  return CLICKABLE.map((id) => hits.find((f) => f.layer.id === id)).find(Boolean);
}

/** The counted bubble under a point (zoomed-out view), if any. */
function bubbleAt(map: maplibregl.Map, point: { x: number; y: number }) {
  if (!map.getLayer(SITE_CLUSTER_ID)) return undefined;
  return map.queryRenderedFeatures([point.x, point.y], { layers: [SITE_CLUSTER_ID] }).find((f) => f.layer.id === SITE_CLUSTER_ID);
}

/** Used when the basemap cannot load (offline, blocked): the map still works, without a background map. */
function fallbackStyle(theme: Theme): StyleSpecification {
  return {
    version: 8,
    sources: {},
    layers: [
      {
        id: "background",
        type: "background",
        paint: { "background-color": theme === "dark" ? "#1b1f26" : "#e9edf1" },
      },
    ],
  };
}

export function MapView({
  focus = null,
  hover = null,
  onSiteClick,
  onSiteHover,
  onViewChange,
  frame = null,
  initialCamera = null,
  siteQuery = "",
}: {
  focus?: MapFocus | null;
  /** The site under the pointer in the list: outlined on the map. */
  hover?: MapFocus | null;
  /** A click on a site polygon picks that site, as picking its row in the list does. */
  onSiteClick?: (focus: MapFocus) => void;
  /** The pointer moved onto a site polygon (or off all of them: null). */
  onSiteHover?: (hover: MapFocus | null) => void;
  /** The visible box after every move, as "west,south,east,north", and where the camera stands. */
  onViewChange?: (bbox: string, camera: Camera) => void;
  /** Where to open the map (the user is coming back to it); a #mapa position in the URL wins. */
  initialCamera?: Camera | null;
  /** Points to frame (a picked voivodeship's or powiat's results); a new array moves the map again. */
  frame?: { lon: number; lat: number }[] | null;
  /** The list's filters as an API query (`tileQuery`): the map draws the same sites as the list. */
  siteQuery?: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const onSiteClickRef = useRef(onSiteClick);
  onSiteClickRef.current = onSiteClick;
  const onSiteHoverRef = useRef(onSiteHover);
  onSiteHoverRef.current = onSiteHover;
  const onViewChangeRef = useRef(onViewChange);
  onViewChangeRef.current = onViewChange;
  const siteQueryRef = useRef(siteQuery);
  const selectedSiteRef = useRef<string | null>(null);
  const initialCameraRef = useRef(initialCamera);
  const [basemapFailed, setBasemapFailed] = useState(false);
  const [basemapIssue, setBasemapIssue] = useState(false);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const theme = useActiveTheme();
  const themeRef = useRef(theme);
  themeRef.current = theme;
  // Set by the map effect; called when the theme changes (the map effect owns the style state).
  const applyThemeRef = useRef<((theme: Theme) => void) | null>(null);
  const [visible, setVisible] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(LAYER_GROUPS.map((g) => [g.id, g.defaultOn])),
  );
  const visibleRef = useRef(visible);
  visibleRef.current = visible;
  const coverageOn = visible.coverage === true;
  const [coverageLevel, setCoverageLevel] = useState<CoverageLevel>("gmina");
  const [coverageItem, setCoverageItem] = useState<CoverageItem>("all");
  const [coverageError, setCoverageError] = useState(false);
  // Kept outside React state: the style reload (theme switch, fallback) must re-add the shapes without a refetch.
  const coverageRef = useRef<CoverageCollection>(coverageCollection([]));

  const toggle = useCallback((groupId: string, on: boolean) => {
    const next = { ...visibleRef.current, [groupId]: on };
    visibleRef.current = next;
    setVisible(next);
    if (mapRef.current) applyVisibility(mapRef.current, next);
  }, []);

  useEffect(() => {
    if (!container.current) return;
    // `shown` is the theme of the style the map has or is loading; the fallback keeps the theme it was shown in.
    let shown: Theme = themeRef.current;
    const start = initialCameraRef.current;
    const map = new maplibregl.Map({
      container: container.current,
      style: BASEMAP_STYLES[shown],
      transformRequest: (url) => proxyBasemapRequest(url),
      ...(start
        ? { center: [start.lng, start.lat] as [number, number], zoom: start.zoom }
        : { bounds: AOI_BOUNDS, fitBoundsOptions: { padding: 24 } }),
      hash: "mapa", // map position lives in the URL (#mapa=zoom/lat/lng) so a view can be shared
      attributionControl: { compact: true },
      maxBounds: [
        [10.5, 47.5],
        [27.5, 56.5],
      ],
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");

    let popup: maplibregl.Popup | null = null;
    map.on("click", (e: maplibregl.MapMouseEvent) => {
      popup?.remove();
      const bubble = bubbleAt(map, e.point);
      if (bubble?.geometry.type === "Point") {
        // A bubble stands for many sites: zoom in on it instead of picking one.
        const [lng, lat] = bubble.geometry.coordinates as [number, number];
        map.easeTo({ center: [lng, lat], zoom: clusterZoomTarget(map.getZoom()) });
        return;
      }
      const feature = featureAt(map, e.point);
      if (!feature) {
        // Bare map: offer to check the parcel under the click.
        popup = new maplibregl.Popup({ maxWidth: "320px", className: "dclh-popup-shell" })
          .setLngLat([e.lngLat.lng, e.lngLat.lat])
          .setDOMContent(renderPopup(placePopup(e.lngLat.lng, e.lngLat.lat), true))
          .addTo(map);
        return;
      }
      const props = feature.properties ?? {};
      if (SITE_LAYER_IDS.includes(feature.layer.id)) {
        // A site is picked, not described: the page shows it beside the map. A dot knows where its site is.
        const at = feature.geometry.type === "Point" ? (feature.geometry.coordinates as [number, number]) : null;
        const picked = siteFocus(props, at ? { lng: at[0], lat: at[1] } : e.lngLat);
        if (picked) onSiteClickRef.current?.(picked);
        return;
      }
      const isStation = STATION_LAYER_IDS.includes(feature.layer.id);
      // A station is a point: use its own position, not where the cursor landed.
      const [lng, lat] =
        isStation && feature.geometry.type === "Point"
          ? (feature.geometry.coordinates as [number, number])
          : [e.lngLat.lng, e.lngLat.lat];
      const model = isStation ? stationPopup(props, lng, lat) : linePopup(props, lng, lat);
      popup = new maplibregl.Popup({
        maxWidth: "320px",
        className: "dclh-popup-shell",
      })
        .setLngLat([lng, lat])
        .setDOMContent(renderPopup(model, !isStation))
        .addTo(map);
    });
    let hoveredSite: string | null = null;
    map.on("mousemove", (e: maplibregl.MapMouseEvent) => {
      const feature = featureAt(map, e.point);
      map.getCanvas().style.cursor = bubbleAt(map, e.point) || feature ? "pointer" : "";
      // Tell the list which candidate is under the pointer, only when that changes.
      const over = feature && SITE_LAYER_IDS.includes(feature.layer.id) ? siteFocus(feature.properties ?? {}, e.lngLat) : null;
      if ((over?.siteId ?? null) !== hoveredSite) {
        hoveredSite = over?.siteId ?? null;
        onSiteHoverRef.current?.(over);
      }
    });
    map.on("mouseout", () => {
      if (hoveredSite !== null) onSiteHoverRef.current?.(null);
      hoveredSite = null;
    });
    // The list can follow the map ("Szukaj w tym obszarze"): report the box once the map is ready and after each move.
    // A map hidden on a phone has no size, so its box means nothing and is not reported.
    const reportView = () => {
      if (!container.current?.clientWidth) return;
      const { lng, lat } = map.getCenter();
      onViewChangeRef.current?.(viewBbox(map), { lng, lat, zoom: map.getZoom() });
    };
    map.on("load", reportView);
    map.on("moveend", reportView);

    // Fall back when the basemap style fails to load, or hangs (blocked networks often drop silently).
    let settled = false;
    let usingFallback = false;
    let timer = 0;
    let issueTimer = 0;
    const armTimer = () => {
      settled = false;
      window.clearTimeout(timer);
      timer = window.setTimeout(switchToFallback, BASEMAP_TIMEOUT_MS);
    };
    function switchToFallback() {
      if (settled) return;
      settled = true;
      usingFallback = true;
      setBasemapFailed(true);
      map.setStyle(fallbackStyle(shown));
    }
    armTimer();
    map.on("style.load", () => {
      // Runs for every style: setStyle() drops our layers, so they are added again after each one (basemap, theme
      // switch, fallback). Layers and visibility come from React state via visibleRef, so they survive a theme switch.
      addGridLayers(map, visibleRef.current, shown === "dark", selectedSiteRef.current, coverageRef.current, siteQueryRef.current);
      settled = true;
      window.clearTimeout(timer);
    });
    applyThemeRef.current = (next: Theme) => {
      if (next === shown) return;
      shown = next;
      if (usingFallback) {
        map.setStyle(fallbackStyle(next));
        return;
      }
      armTimer();
      map.setStyle(BASEMAP_STYLES[next]);
    };
    // Only a basemap style failure justifies the fallback. Errors after the style loaded (e.g. 404 tiles for
    // our own, still empty, Martin layers) must not replace the basemap.
    map.on("error", (e: { error?: Error; sourceId?: string }) => {
      if (!settled) {
        switchToFallback();
        return;
      }
      // After the style loaded, errors of our own (still empty) Martin sources are expected; anything else is the
      // basemap's tiles, glyphs or sprites failing (blocked host, ad blocker): surface it instead of a silent blank map.
      // The raw message (often a full tile URL) goes to the console; the banner says it in Polish and goes away
      // BASEMAP_ISSUE_MS after the last error, since one failed tile (a passing 500) must not stay on screen.
      if (!e.sourceId || !OWN_SOURCES.has(e.sourceId)) {
        console.warn("basemap:", e.error?.message);
        setBasemapIssue(true);
        window.clearTimeout(issueTimer);
        issueTimer = window.setTimeout(() => setBasemapIssue(false), BASEMAP_ISSUE_MS);
      }
    });
    // The container is `hidden` (0x0) on phones until "Mapa" is selected: resize when it gets a real size.
    const resizer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => map.resize());
    resizer?.observe(container.current);
    return () => {
      resizer?.disconnect();
      window.clearTimeout(timer);
      window.clearTimeout(issueTimer);
      applyThemeRef.current = null;
      mapRef.current = null;
      map.remove();
    };
  }, []);

  // Coverage shapes for the chosen level and item, fetched only while the layer is on.
  useEffect(() => {
    if (!coverageOn) return;
    let current = true;
    setCoverageError(false);
    unwrap(
      api.GET("/api/coverage", {
        params: { query: { level: coverageLevel, item: coverageItem, include_geometry: true } },
      }),
    )
      .then((data) => {
        if (!current) return;
        coverageRef.current = coverageCollection(data.areas);
        if (mapRef.current) setCoverageData(mapRef.current, coverageRef.current);
      })
      .catch(() => {
        if (current) setCoverageError(true);
      });
    return () => {
      current = false;
    };
  }, [coverageOn, coverageLevel, coverageItem]);

  // The list's filters changed. The first value goes in with the layers, so only a new one asks for tiles again.
  useEffect(() => {
    if (siteQueryRef.current === siteQuery) return;
    siteQueryRef.current = siteQuery;
    if (mapRef.current) setSiteQuery(mapRef.current, siteQuery);
  }, [siteQuery]);

  // Switch the basemap when the theme changes. The map effect above runs first, so on mount this is a no-op.
  useEffect(() => {
    applyThemeRef.current?.(theme);
  }, [theme]);

  // Fly to the site picked in the list and mark it. Declared after the effect that creates the map, so it exists.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!focus) {
      selectedSiteRef.current = null;
      setSiteHighlight(map, null);
      return;
    }
    map.resize(); // the map is hidden (0x0) on phones until "Mapa" is selected
    selectedSiteRef.current = focus.siteId;
    setSiteHighlight(map, focus.siteId);
    if (!focus.keepCamera) map.flyTo({ center: [focus.lon, focus.lat], zoom: focus.zoom ?? FOCUS_ZOOM });
    const marker = new maplibregl.Marker({ color: "#2563eb" }).setLngLat([focus.lon, focus.lat]).addTo(map);
    return () => {
      marker.remove();
    };
  }, [focus]);

  // Frame the results of a picked area. One point (or many close ones) stops at FRAME_MAX_ZOOM, not at a parcel.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !frame || frame.length === 0) return;
    map.resize();
    const bounds = new maplibregl.LngLatBounds();
    for (const p of frame) bounds.extend([p.lon, p.lat]);
    map.fitBounds(bounds, { padding: 60, maxZoom: FRAME_MAX_ZOOM });
  }, [frame]);

  // Outline the site hovered in the list, and ring its position so it shows from far out, where sites are bubbles.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !hover) return;
    setSiteHover(map, hover.siteId);
    const ring = document.createElement("div");
    ring.className = "pointer-events-none size-5 rounded-full border-[3px] border-[#2563eb] bg-white/40";
    ring.dataset.testid = "hover-ring";
    const marker = new maplibregl.Marker({ element: ring }).setLngLat([hover.lon, hover.lat]).addTo(map);
    return () => {
      marker.remove();
      // On unmount the map effect's cleanup (declared first) has already removed the map, and MapLibre throws on
      // style calls after remove(). A throw in a cleanup unmounted the whole app: leaving the list through
      // "Więcej informacji" with the pointer on a row showed a blank page (10.12.2026).
      if (mapRef.current === map) setSiteHover(map, null);
    };
  }, [hover]);

  return (
    <div className="relative h-full w-full">
      <div ref={container} className="h-full w-full" data-testid="map" aria-label="Mapa" role="region" />
      <LayerControl visible={visible} onToggle={toggle}>
        {coverageOn && (
          <CoverageControls level={coverageLevel} item={coverageItem} onLevel={setCoverageLevel} onItem={setCoverageItem} />
        )}
      </LayerControl>
      {coverageOn && coverageError && (
        <div role="status" className="absolute bottom-16 left-3 rounded-md border bg-surface px-3 py-1.5 text-xs text-bad shadow-sm">
          Nie udało się wczytać pokrycia danych.
        </div>
      )}
      {!basemapFailed && basemapIssue && (
        <div className="absolute bottom-8 left-3 max-w-sm rounded-md border bg-surface px-3 py-1.5 text-xs text-muted-foreground shadow-sm">
          Część podkładu mapowego nie wczytała się. Przesuń lub przybliż mapę, aby spróbować ponownie.
        </div>
      )}
      {basemapFailed && (
        <div className="absolute bottom-8 left-3 rounded-md border bg-surface px-3 py-1.5 text-xs text-muted-foreground shadow-sm">
          Podkład mapowy niedostępny – mapa działa bez tła.
        </div>
      )}
    </div>
  );
}
