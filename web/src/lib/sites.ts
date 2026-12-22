import type { components } from "@/api/schema";
import { formatHa, formatNumber } from "@/lib/format";

export type SiteSummary = components["schemas"]["SiteSummary"];
export type SiteGroups = components["schemas"]["SiteGroups"];
export type SiteDetail = components["schemas"]["SiteDetail"];
/** A site the user picked in the list; the map flies to it. A new object per click, so picking it again re-centres. */
export interface MapFocus {
  siteId: string;
  lon: number;
  lat: number;
  /** Zoom to fly to; the default frames one site. */
  zoom?: number;
  /** Only mark the site: the map already shows where the user left it. */
  keepCamera?: boolean;
}

export type GridBadge = SiteSummary["grid_badge"];
export type Confidence = components["schemas"]["FactOut"]["confidence"];

export const SORT_OPTIONS = [
  { value: "score", label: "Punktacja" },
  { value: "upside", label: "Potencjał" },
  { value: "completeness", label: "Kompletność danych" },
  { value: "area", label: "Powierzchnia" },
  { value: "mw", label: "Szacowana moc" },
] as const;
export type SortKey = (typeof SORT_OPTIONS)[number]["value"];

/** The grid badges a filter can pick; "Brak danych" is what remains, so it is not offered. */
export const GRID_BADGE_OPTIONS = ["Opublikowana moc", "Bliskość sieci"] as const satisfies readonly GridBadge[];

/**
 * Brief 2.2: the target is 60 MW. The minimum area is the scorer's job (10 ha, 5 ha within 50 km of Warsaw), so the
 * area filter starts off: a default of 10 ha would hide the 5–10 ha sites near Warsaw.
 */
export const MW_OPTIONS = [0, 60, 100, 150] as const;
export const HA_OPTIONS = [0, 5, 10, 20, 30] as const;

/**
 * The investor profiles a site can be judged for ("" = no profile: the plain ranked list). The labels are tabs in a
 * row that must fit a 320 px phone, so they are short; `title` is the full name where the tab shortens it.
 */
export const PROFILE_OPTIONS = [
  { value: "", label: "Wszystkie", title: undefined },
  { value: "built", label: "Budowane", title: undefined },
  { value: "container", label: "Kontenerowe", title: undefined },
  { value: "pse100", label: "PSE 100+", title: "Kampus PSE 100+ (beta)" },
] as const;
export type ProfileKey = (typeof PROFILE_OPTIONS)[number]["value"];

/** The three answers a profile gives, as tabs; "promising" is green and yellow together: the sites to act on. */
export type SiteGroup = "promising" | "manual" | "red";
export const SITE_GROUPS: readonly { value: SiteGroup; label: string }[] = [
  { value: "promising", label: "rokujące" },
  { value: "manual", label: "do weryfikacji" },
  { value: "red", label: "odpada" },
];

/** A site's group in the picked profile; without one, the better of the two data-centre verdicts (as the API does). */
export function siteGroup(site: Pick<SiteSummary, "profile_categories">, profile: ProfileKey): SiteGroup {
  const all = site.profile_categories;
  const verdicts = profile ? [all?.[profile]] : [all?.built, all?.container];
  if (verdicts.some((v) => v === "green" || v === "yellow")) return "promising";
  return verdicts.every((v) => v === "red") ? "red" : "manual";
}

export interface SiteFilters {
  sort: SortKey;
  minMw: number;
  minHa: number;
  includeExcluded: boolean;
  /** TERYT code of the voivodeship (2 digits) and of the powiat (4 digits); "" means any. A powiat lies in one voivodeship. */
  voivodeship: string;
  powiat: string;
  profile: ProfileKey;
  /** Which of the three verdict tabs is open. */
  group: SiteGroup;
  /** "" means any badge. */
  gridBadge: "" | (typeof GRID_BADGE_OPTIONS)[number];
  /** Only sites flagged "Duży kampus" / "Do podziału". */
  largeCampus: boolean;
  splitSuggested: boolean;
  frozenGmina: boolean;
  /** Only sites with a PSE 220/400 kV node within this many km; null means off. */
  maxNodeKm: number | null;
}

export const DEFAULT_FILTERS: SiteFilters = {
  sort: "score",
  minMw: 60,
  minHa: 0,
  includeExcluded: false,
  voivodeship: "",
  powiat: "",
  profile: "",
  group: "promising",
  gridBadge: "",
  largeCampus: false,
  splitSuggested: false,
  frozenGmina: false,
  maxNodeKm: null,
};

/** The API's bounds for `max_node_km`: above 0, at most 200 km. */
export const MAX_NODE_KM = 200;

/** "12,5" or "12.5" as km within the API's bounds; anything else (empty included) means off. */
export function parseNodeKm(value: string | null): number | null {
  if (value === null || value.trim() === "") return null;
  const n = Number(value.trim().replace(",", "."));
  return Number.isFinite(n) && n > 0 && n <= MAX_NODE_KM ? n : null;
}

/** A TERYT code from the URL, kept only when it has the right shape: anything else would only earn a 422. */
const terytOption = (value: string | null, digits: number): string =>
  value !== null && new RegExp(`^\\d{${digits}}$`).test(value) ? value : "";

/** A numeric URL value, kept only when it is one of the offered options. */
const numberOption = (options: readonly number[], value: string | null, fallback: number): number => {
  const n = Number(value);
  return value !== null && options.includes(n) ? n : fallback;
};

/** Reads filters from the URL, so a filtered list can be bookmarked and shared (brief 8.1). */
export function parseFilters(params: URLSearchParams): SiteFilters {
  const sort = SORT_OPTIONS.map((o) => o.value).find((v) => v === params.get("sort")) ?? DEFAULT_FILTERS.sort;
  const powiat = terytOption(params.get("powiat"), 4);
  const profile = PROFILE_OPTIONS.map((o) => o.value).find((v) => v !== "" && v === params.get("profile")) ?? "";
  return {
    sort,
    minMw: numberOption(MW_OPTIONS, params.get("minMw"), DEFAULT_FILTERS.minMw),
    minHa: numberOption(HA_OPTIONS, params.get("minHa"), DEFAULT_FILTERS.minHa),
    includeExcluded: params.get("excluded") === "1",
    // The powiat code starts with its voivodeship's, so a powiat in the URL also fixes the voivodeship.
    voivodeship: powiat ? powiat.slice(0, 2) : terytOption(params.get("woj"), 2),
    powiat,
    profile,
    group: SITE_GROUPS.find((g) => g.value === params.get("ocena"))?.value ?? DEFAULT_FILTERS.group,
    gridBadge: GRID_BADGE_OPTIONS.find((b) => b === params.get("siec")) ?? "",
    largeCampus: params.get("kampus") === "1",
    splitSuggested: params.get("podzial") === "1",
    frozenGmina: params.get("zamrozone") === "1",
    maxNodeKm: parseNodeKm(params.get("wezel")),
  };
}

/** Writes only the values that differ from the defaults, so the default URL stays clean. */
export function toParams(filters: SiteFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.sort !== DEFAULT_FILTERS.sort) params.set("sort", filters.sort);
  if (filters.minMw !== DEFAULT_FILTERS.minMw) params.set("minMw", String(filters.minMw));
  if (filters.minHa !== DEFAULT_FILTERS.minHa) params.set("minHa", String(filters.minHa));
  if (filters.includeExcluded) params.set("excluded", "1");
  if (filters.voivodeship) params.set("woj", filters.voivodeship);
  if (filters.powiat) params.set("powiat", filters.powiat);
  if (filters.profile) params.set("profile", filters.profile);
  if (filters.group !== DEFAULT_FILTERS.group) params.set("ocena", filters.group);
  if (filters.gridBadge) params.set("siec", filters.gridBadge);
  if (filters.largeCampus) params.set("kampus", "1");
  if (filters.splitSuggested) params.set("podzial", "1");
  if (filters.frozenGmina) params.set("zamrozone", "1");
  if (filters.maxNodeKm !== null) params.set("wezel", String(filters.maxNodeKm));
  return params;
}

/** The defaults for every filter; the profile, the verdict tab and the sort order are not filters, so they stay. */
export const clearFilters = (filters: SiteFilters): SiteFilters => ({
  ...DEFAULT_FILTERS,
  profile: filters.profile,
  group: filters.group,
  sort: filters.sort,
});

/**
 * The filters that differ from the defaults, as a short Polish line next to the result count; "" when none do.
 * The profile, the verdict tab and the sort order have their own controls on screen, so they are left out.
 * `areaName` is the picked powiat's or voivodeship's name; until it is loaded the line only says that one is picked.
 */
export function describeFilters(filters: SiteFilters, areaName?: string): string {
  const parts: string[] = [];
  if (filters.powiat) parts.push(areaName ?? "wybrany powiat");
  else if (filters.voivodeship) parts.push(areaName ?? "wybrane województwo");
  if (filters.minMw !== DEFAULT_FILTERS.minMw) parts.push(filters.minMw > 0 ? `od ${filters.minMw} MW` : "moc dowolna");
  if (filters.minHa !== DEFAULT_FILTERS.minHa) parts.push(`powierzchnia od ${filters.minHa} ha`);
  if (filters.includeExcluded) parts.push("z wykluczonymi");
  if (filters.gridBadge) parts.push(`sieć: ${filters.gridBadge.toLowerCase()}`);
  if (filters.largeCampus) parts.push("duży kampus");
  if (filters.splitSuggested) parts.push("do podziału");
  if (filters.frozenGmina) parts.push("gmina bez planu ogólnego");
  if (filters.maxNodeKm !== null) parts.push(`węzeł 220/400 kV PSE do ${formatNumber(filters.maxNodeKm)} km`);
  return parts.join(", ");
}

/** How many filters behind the "Filtry" button differ from the defaults. A powiat fixes its voivodeship: together one. */
export function countActiveFilters(filters: SiteFilters): number {
  const d = DEFAULT_FILTERS;
  return [
    filters.minMw !== d.minMw,
    filters.minHa !== d.minHa,
    filters.includeExcluded,
    filters.voivodeship !== "" || filters.powiat !== "",
    filters.gridBadge !== "",
    filters.largeCampus,
    filters.splitSuggested,
    filters.frozenGmina,
    filters.maxNodeKm !== null,
  ].filter(Boolean).length;
}

/** "1 wynik", "3 wyniki", "4535 wyników" (Polish plural rules). */
export function resultCount(n: number): string {
  const few = n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14);
  return `${formatNumber(n, 0)} ${n === 1 ? "wynik" : few ? "wyniki" : "wyników"}`;
}

/** "gm. X, pow. Y" for a list row; the card adds the voivodeship. Names the API could not resolve are left out. */
export function placeLine(site: Pick<SiteSummary, "gmina" | "powiat" | "voivodeship">, withVoivodeship = false): string {
  const parts = [
    site.gmina && `gm. ${site.gmina}`,
    site.powiat && `pow. ${site.powiat.replace(/^powiat\s+/i, "")}`,
    withVoivodeship && site.voivodeship && `woj. ${site.voivodeship}`,
  ];
  return parts.filter(Boolean).join(", ");
}

/** "Włocławek, 11,6 ha": how a site is called on the card and in the list beside it. */
export const siteTitle = (site: Pick<SiteSummary, "gmina" | "area_ha">): string => `${site.gmina ?? "Lokalizacja"}, ${formatHa(site.area_ha)}`;

/** Geoportal's parcel finder: opens the national map on the parcel (TERYT parcel id). */
export const geoportalParcelUrl = (parcelId: string) =>
  `https://mapy.geoportal.gov.pl/imap/Imgp_2.html?identifyParcel=${encodeURIComponent(parcelId)}`;

/** Keeps the first row of each site: a site that moved between two pages must show once. */
export function uniqueBySiteId<T extends { site_id: string }>(items: readonly T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    if (seen.has(item.site_id)) return false;
    seen.add(item.site_id);
    return true;
  });
}

export const CONFIDENCE_LABEL: Record<Confidence, string> = {
  verified: "Zweryfikowane",
  estimated: "Szacunek",
  missing: "Brak danych",
};

export const CATEGORY_LABEL: Record<string, string> = {
  grid: "Sieć energetyczna",
  zoning: "Plan zagospodarowania",
  land: "Działka",
  connectivity: "Połączenia",
  bonus: "Bonusy",
  penalty: "Kary",
};

/** The marks of the Protokół: ✓ checked, ≈ estimate, ? no data, ✕ condition not met. */
export type MarkKind = "ok" | "est" | "unk" | "bad";

export function markForConfidence(confidence: Confidence): MarkKind {
  return confidence === "verified" ? "ok" : confidence === "estimated" ? "est" : "unk";
}

/**
 * Score criteria that no data feeds in this version (docs/SOURCES.md): the environmental decisions and public sellers
 * are manual-only. They
 * always count as 0 points, so the Protokół folds them into one line. Same keys as `NO_DATA_YET` in parcel_check.py.
 */
export const NOT_YET_KEYS: ReadonlySet<string> = new Set(["bonus_env", "bonus_seller"]);


/** The map focus a link names, or null when it names no valid point (the map then opens as usual). */
export function focusFromParams(params: URLSearchParams): MapFocus | null {
  const lat = Number(params.get("lat"));
  const lon = Number(params.get("lon"));
  if (!params.get("lat") || !params.get("lon") || !Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  const zoom = Number(params.get("zoom"));
  return { siteId: params.get("site") ?? "", lat, lon, zoom: zoom >= 1 && zoom <= 20 ? zoom : undefined };
}
