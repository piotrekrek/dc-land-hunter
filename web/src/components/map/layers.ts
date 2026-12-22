import type {
  ExpressionSpecification,
  FilterSpecification,
  GeoJSONSource,
  LayerSpecification,
  Map as MapLibreMap,
  SourceSpecification,
  VectorTileSource,
} from "maplibre-gl";

import { COVERAGE_BAND_EDGES, coverageBandLabel, type CoverageCollection } from "@/lib/coverage";
import { SITE_GROUPS, type MapFocus, type SiteGroup } from "@/lib/sites";

import type { TileProps } from "./popup";

/** Grid layers served by Martin from the `tiles` schema (brief 8.1: grid by voltage, substations, AOI). */
export interface LayerGroup {
  id: string;
  label: string;
  defaultOn: boolean;
  layerIds: string[];
  /** A group shown under another one: it is drawn only while its parent is on as well. */
  parent?: string;
  /** Legend swatch, for layers drawn in one colour. */
  color?: string;
  /** Legend entries, for layers drawn in several colours. */
  legend?: { color: string; label: string }[];
}

const tileUrl = (name: string) => `${globalThis.location?.origin ?? ""}/tiles/${name}/{z}/{x}/{y}`;

/** Outlines are drawn from this zoom; below it a site is a dot, or part of a counted bubble (`SITE_OUTLINE_ZOOM` in the API). */
export const SITE_MIN_ZOOM = 11;
/** The site tiles come from the API, not from Martin: they follow the filters of the list. */
export const SITES_SOURCE_ID = "sites";
export const siteTiles = (query: string): string[] => [`${globalThis.location?.origin ?? ""}/api/site-tiles/{z}/{x}/{y}?${query}`];

const SOURCES: Record<string, SourceSpecification> = {
  aoi: { type: "vector", tiles: [tileUrl("aoi")], maxzoom: 12 },
  lines: { type: "vector", tiles: [tileUrl("lines")], minzoom: 4 },
  substations: { type: "vector", tiles: [tileUrl("substations")], minzoom: 5 },
};

/** Site colours by verdict group, the same three as on "Stacje PSE". Hex, because MapLibre cannot read oklch tokens. */
export const SITE_COLORS: Record<SiteGroup, string> = { promising: "#e39b2c", manual: "#6b737c", red: "#ba3630" };
const SITE_TONE_EXPRESSION: ExpressionSpecification = [
  "match",
  ["get", "tone"],
  "promising",
  SITE_COLORS.promising,
  "red",
  SITE_COLORS.red,
  SITE_COLORS.manual,
];

/** Coverage bands, from low to high coverage: a sequential blue-green scale that stays readable on both basemaps. */
export const COVERAGE_COLORS = ["#ffffcc", "#c7e9b4", "#7fcdbb", "#41b6c4", "#225ea8"] as const;
export const COVERAGE_SOURCE_ID = "coverage";
export const COVERAGE_FILL_ID = "coverage-fill";
export const COVERAGE_LINE_ID = "coverage-line";
const EMPTY_COVERAGE: CoverageCollection = { type: "FeatureCollection", features: [] };

/** Step over the 0–1 share: one colour per band. Shares arrive as numbers, so no `to-number` is needed. */
const COVERAGE_COLOR_EXPRESSION: ExpressionSpecification = [
  "step",
  ["get", "share"],
  COVERAGE_COLORS[0],
  ...COVERAGE_BAND_EDGES.slice(1).flatMap((edge, i) => [edge, COVERAGE_COLORS[i + 1]!]),
];

export const SITE_FILL_ID = "sites-fill";
/** The selected site's outline, drawn on top; its filter picks one site by `site_id`. */
export const SITE_HIGHLIGHT_ID = "sites-selected";
/** The site under the pointer (list row or map), drawn above the selection outline. */
export const SITE_HOVER_ID = "sites-hover";
export const SITE_CLUSTER_ID = "site-clusters";
export const SITE_CLUSTER_LABEL_ID = "site-clusters-count";

/** One site, sized by its area; a bubble (`n` sites) is sized by their number and says it. */
export const SITE_DOT_ID = "site-dots";

/** Where a click on a bubble zooms to: two levels in, but no further than just past the zoom that shows outlines. */
export function clusterZoomTarget(zoom: number): number {
  return Math.min(zoom + 2, SITE_MIN_ZOOM + 1);
}
/** Stations whose voltage OSM does not give: thousands of them, so they get their own checkbox. */
export const UNKNOWN_STATIONS_ID = "substations-unknown-circle";
export const STATION_LAYER_IDS: string[] = ["substations-circle", UNKNOWN_STATIONS_ID];

export function siteHighlightFilter(siteId: string | null): FilterSpecification {
  // Site ids are never empty, so a null selection matches nothing.
  return ["==", ["get", "site_id"], siteId ?? ""];
}

/** Id of the group that switches every grid layer (lines and stations) at once. */
export const GRID_GROUP_ID = "grid";

/** The focus a click on a site polygon selects: the same shape as picking its row in the list. */
export function siteFocus(props: TileProps, at: { lng: number; lat: number }): MapFocus | null {
  return typeof props.site_id === "string" && props.site_id ? { siteId: props.site_id, lon: at.lng, lat: at.lat } : null;
}

/** Ids of our own sources (Martin and the API); any other source error belongs to the basemap. */
export const OWN_SOURCES: ReadonlySet<string> = new Set([...Object.keys(SOURCES), SITES_SOURCE_ID]);

// Voltage colours: distinct in hue and lightness so they stay apart for common colour-vision deficiencies.
export const VOLTAGE_COLORS = { v110: "#2b6cb0", v220: "#d97706", v400: "#b91c1c" } as const;

/**
 * One layer per line voltage, so each can be switched on its own. Bounds are in volts, as OSM tags them.
 * The 400 kV band starts at 380 kV, the value OSM uses for part of the 400 kV network; 450 kV lines land there too.
 */
export const LINE_BANDS = [
  { id: "lines-110", label: "110 kV", color: VOLTAGE_COLORS.v110, min: 110_000, max: 220_000 },
  { id: "lines-220", label: "220 kV", color: VOLTAGE_COLORS.v220, min: 220_000, max: 380_000 },
  { id: "lines-400", label: "400 kV", color: VOLTAGE_COLORS.v400, min: 380_000, max: Number.MAX_SAFE_INTEGER },
] as const;

export const LINE_LAYER_IDS: string[] = LINE_BANDS.map((band) => band.id);

const LINE_LAYERS: LayerSpecification[] = LINE_BANDS.map(
  (band): LayerSpecification => ({
    id: band.id,
    type: "line",
    source: "lines",
    "source-layer": "lines",
    filter: [
      "all",
      [">=", ["get", "voltage"], band.min],
      ["<", ["get", "voltage"], band.max],
    ] satisfies FilterSpecification,
    paint: {
      "line-color": band.color,
      "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.6, 12, 2.4],
    },
  }),
);

const COVERAGE_LAYERS: LayerSpecification[] = [
  {
    id: COVERAGE_FILL_ID,
    type: "fill",
    source: COVERAGE_SOURCE_ID,
    paint: { "fill-color": COVERAGE_COLOR_EXPRESSION, "fill-opacity": 0.55 },
  },
  {
    id: COVERAGE_LINE_ID,
    type: "line",
    source: COVERAGE_SOURCE_ID,
    paint: { "line-color": COVERAGE_COLOR_EXPRESSION, "line-width": 1 },
  },
];

export const LAYERS: LayerSpecification[] = [
  {
    id: "aoi-fill",
    type: "fill",
    source: "aoi",
    "source-layer": "aoi",
    paint: { "fill-color": "#0a5c7e", "fill-opacity": 0.06 },
  },
  {
    id: "aoi-line",
    type: "line",
    source: "aoi",
    "source-layer": "aoi",
    paint: { "line-color": "#0a5c7e", "line-width": 1.5, "line-dasharray": [3, 2] },
  },
  // Coverage sits under the sites and lines, so the candidates stay clickable on top of it.
  ...COVERAGE_LAYERS,
  {
    id: SITE_FILL_ID,
    type: "fill",
    source: SITES_SOURCE_ID,
    "source-layer": "sites",
    paint: { "fill-color": SITE_TONE_EXPRESSION, "fill-opacity": 0.45 },
  },
  {
    id: "sites-line",
    type: "line",
    source: SITES_SOURCE_ID,
    "source-layer": "sites",
    paint: { "line-color": SITE_TONE_EXPRESSION, "line-width": 1.5 },
  },
  ...LINE_LAYERS,
  {
    id: "substations-circle",
    type: "circle",
    source: "substations",
    "source-layer": "substations",
    filter: ["!=", ["get", "cls"], "UNKNOWN_VOLTAGE"] satisfies FilterSpecification,
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2, 12, 6],
      "circle-color": [
        "match",
        ["get", "cls"],
        "NODE_220_400",
        VOLTAGE_COLORS.v400,
        "GPZ_110_SN",
        VOLTAGE_COLORS.v110,
        "#6b7280",
      ],
      "circle-stroke-color": "#111827",
      "circle-stroke-width": 1,
    },
  },
  {
    id: UNKNOWN_STATIONS_ID,
    type: "circle",
    source: "substations",
    "source-layer": "substations",
    filter: ["==", ["get", "cls"], "UNKNOWN_VOLTAGE"] satisfies FilterSpecification,
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2, 12, 6],
      "circle-color": "#ffffff",
      "circle-stroke-color": "#111827",
      "circle-stroke-width": 1,
    },
  },
  {
    id: SITE_CLUSTER_ID,
    type: "circle",
    source: SITES_SOURCE_ID,
    "source-layer": "site_points",
    maxzoom: SITE_MIN_ZOOM,
    filter: [">", ["get", "n"], 1] satisfies FilterSpecification,
    paint: {
      "circle-color": SITE_TONE_EXPRESSION,
      "circle-opacity": 0.9,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["get", "n"]], 1, 12, 70, 34],
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 2,
    },
  },
  {
    id: SITE_CLUSTER_LABEL_ID,
    type: "symbol",
    source: SITES_SOURCE_ID,
    "source-layer": "site_points",
    maxzoom: SITE_MIN_ZOOM,
    filter: [">", ["get", "n"], 1] satisfies FilterSpecification,
    layout: {
      "text-field": ["to-string", ["get", "n"]],
      // Both OpenFreeMap styles ship this font; the fallback style has no glyphs, so there the bubbles have no number.
      "text-font": ["Noto Sans Regular"],
      "text-size": 13,
      "text-allow-overlap": true,
      "text-ignore-placement": true,
    },
    // White on the amber of the promising sites is below 3:1.
    paint: { "text-color": ["match", ["get", "tone"], "promising", "#1f1500", "#ffffff"] },
  },
  {
    id: SITE_DOT_ID,
    type: "circle",
    source: SITES_SOURCE_ID,
    "source-layer": "site_points",
    maxzoom: SITE_MIN_ZOOM,
    filter: ["==", ["get", "n"], 1] satisfies FilterSpecification,
    paint: {
      "circle-color": SITE_TONE_EXPRESSION,
      "circle-opacity": 0.9,
      // Bigger land, bigger dot; smaller on the whole country, so neighbours stay apart.
      "circle-radius": [
        "interpolate",
        ["linear"],
        ["zoom"],
        5,
        ["interpolate", ["linear"], ["sqrt", ["get", "area_ha"]], 2, 3.5, 12, 10],
        9,
        ["interpolate", ["linear"], ["sqrt", ["get", "area_ha"]], 2, 6, 12, 16],
      ],
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 1.5,
    },
  },
  {
    id: SITE_HIGHLIGHT_ID,
    type: "line",
    source: SITES_SOURCE_ID,
    "source-layer": "sites",
    filter: siteHighlightFilter(null),
    paint: { "line-color": "#ffffff", "line-width": 3 },
  },
  {
    id: SITE_HOVER_ID,
    type: "line",
    source: SITES_SOURCE_ID,
    "source-layer": "sites",
    filter: siteHighlightFilter(null),
    paint: { "line-color": "#2563eb", "line-width": 4 },
  },
];

const SITE_LEGEND: NonNullable<LayerGroup["legend"]> = SITE_GROUPS.map((g) => ({ color: SITE_COLORS[g.value], label: g.label }));

const COVERAGE_LEGEND: NonNullable<LayerGroup["legend"]> = COVERAGE_COLORS.map((color, band) => ({
  color,
  label: coverageBandLabel(band),
}));

export const LAYER_GROUPS: LayerGroup[] = [
  { id: "aoi", label: "Obszar poszukiwań (AOI)", defaultOn: true, layerIds: ["aoi-fill", "aoi-line"] },
  {
    id: "sites",
    label: "Kandydaci (działki)",
    defaultOn: true,
    layerIds: [SITE_FILL_ID, "sites-line", SITE_HIGHLIGHT_ID, SITE_HOVER_ID, SITE_DOT_ID, SITE_CLUSTER_ID, SITE_CLUSTER_LABEL_ID],
    legend: SITE_LEGEND,
  },
  {
    id: "coverage",
    label: "Pokrycie danych",
    defaultOn: false,
    layerIds: [COVERAGE_FILL_ID, COVERAGE_LINE_ID],
    legend: COVERAGE_LEGEND,
  },
  // One switch for the whole grid, so the lines and the station dots can be cleared off the candidates at once.
  { id: GRID_GROUP_ID, label: "Sieć energetyczna", defaultOn: true, layerIds: [] },
  ...LINE_BANDS.map((band) => ({
    id: band.id,
    label: `Linie ${band.label}`,
    defaultOn: true,
    layerIds: [band.id],
    color: band.color,
    parent: GRID_GROUP_ID,
  })),
  {
    id: "substations",
    label: "Stacje (GPZ, węzły)",
    defaultOn: true,
    layerIds: ["substations-circle"],
    parent: GRID_GROUP_ID,
  },
  {
    id: "substations-unknown",
    label: "Stacje o nieznanym napięciu",
    defaultOn: false,
    parent: GRID_GROUP_ID,
    layerIds: [UNKNOWN_STATIONS_ID],
    color: "#ffffff",
  },
];

/**
 * The dark basemap paints buildings (fill rgb(10,10,10)) almost the colour of the ground, so they are invisible.
 * Lift them to a readable grey. No-op when the style has no `building` layer (e.g. the fallback style).
 */
export function brightenBuildings(map: MapLibreMap) {
  if (!map.getLayer("building")) return;
  map.setPaintProperty("building", "fill-color", "#2b313a");
  map.setPaintProperty("building", "fill-outline-color", "#5b6573");
}

/** On the dark basemap the navy area outline sinks into the ground and the blue 110 kV lines: draw it in pale mist, thicker. */
function brightenAoi(map: MapLibreMap) {
  map.setPaintProperty("aoi-line", "line-color", "#b9cfda");
  map.setPaintProperty("aoi-line", "line-width", 2);
}

/** (Re)adds sources and layers; call after every `style.load` because `setStyle` removes them. */
export function addGridLayers(
  map: MapLibreMap,
  visible: Record<string, boolean>,
  darkBasemap = true,
  selectedSiteId: string | null = null,
  coverage: CoverageCollection = EMPTY_COVERAGE,
  siteQuery = "",
) {
  // Only the dark basemap needs lighter buildings; the light style already draws them light.
  if (darkBasemap) brightenBuildings(map);
  for (const [id, spec] of Object.entries(SOURCES)) {
    if (!map.getSource(id)) map.addSource(id, spec);
  }
  // Overzoomed past 14: an outline is exact to a metre there.
  if (!map.getSource(SITES_SOURCE_ID)) map.addSource(SITES_SOURCE_ID, { type: "vector", tiles: siteTiles(siteQuery), maxzoom: 14 });
  if (!map.getSource(COVERAGE_SOURCE_ID)) map.addSource(COVERAGE_SOURCE_ID, { type: "geojson", data: coverage });
  for (const layer of LAYERS) {
    if (!map.getLayer(layer.id)) map.addLayer(layer);
  }
  if (darkBasemap) brightenAoi(map);
  applyVisibility(map, visible);
  setSiteHighlight(map, selectedSiteId);
}

/** Replaces the coverage shapes; the source may not exist yet (before the style loads), then nothing happens. */
export function setCoverageData(map: MapLibreMap, collection: CoverageCollection) {
  (map.getSource(COVERAGE_SOURCE_ID) as GeoJSONSource | undefined)?.setData(collection);
}

/** The list's filters changed: the map asks for the tiles of the new ones. Before the style loads there is no source yet. */
export function setSiteQuery(map: MapLibreMap, query: string) {
  (map.getSource(SITES_SOURCE_ID) as VectorTileSource | undefined)?.setTiles(siteTiles(query));
}

/** Outlines the selected site's polygon; null clears the outline. */
export function setSiteHighlight(map: MapLibreMap, siteId: string | null) {
  if (map.getLayer(SITE_HIGHLIGHT_ID)) map.setFilter(SITE_HIGHLIGHT_ID, siteHighlightFilter(siteId));
}

/** The hovered site's outline (list row or pointer on the map); null clears it. */
export function setSiteHover(map: MapLibreMap, siteId: string | null) {
  if (map.getLayer(SITE_HOVER_ID)) map.setFilter(SITE_HOVER_ID, siteHighlightFilter(siteId));
}

/** Whether a group is drawn: its own switch, and its parent's when it has one. */
export function groupOn(group: LayerGroup, visible: Record<string, boolean>): boolean {
  const own = visible[group.id] ?? group.defaultOn;
  if (!group.parent) return own;
  const parent = LAYER_GROUPS.find((g) => g.id === group.parent);
  return own && (parent ? groupOn(parent, visible) : true);
}

/** Applies every group's visibility; a parent switch changes its children too, so all are set again. */
export function applyVisibility(map: MapLibreMap, visible: Record<string, boolean>) {
  for (const group of LAYER_GROUPS) setGroupVisibility(map, group, groupOn(group, visible));
}

export function setGroupVisibility(map: MapLibreMap, group: LayerGroup, on: boolean) {
  for (const id of group.layerIds) {
    if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  }
}

/** The visible box as "west,south,east,north", rounded to about 100 m so a nudge does not refetch the list. */
export function viewBbox(map: Pick<MapLibreMap, "getBounds">): string {
  const b = map.getBounds();
  return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((n) => n.toFixed(3)).join(",");
}
