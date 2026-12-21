/**
 * Click popups for the grid layers. Properties come straight from the Martin tiles (`tiles.substations`,
 * `tiles.lines`), so no API call is needed. Names and operators are free text from OpenStreetMap: the popup is
 * built with DOM nodes and `textContent`, never with an HTML string.
 */
import { formatKm, formatMW, formatNumber } from "@/lib/format";

/** Mirrors `WAY_ID_OFFSET` in the pipeline: ways are stored with this added to their OSM id. */
const WAY_ID_OFFSET = 1_000_000_000_000;

export type TileProps = Record<string, unknown>;

export interface PopupRow {
  label: string;
  value: string;
}

export interface PopupLink {
  label: string;
  href: string;
  /** A page of this app: opened in the same tab. Other links open in a new one. */
  internal?: boolean;
}

export interface PopupModel {
  title: string;
  rows: PopupRow[];
  links: PopupLink[];
  /** "lat; lng" in Polish notation, for the copy button. */
  coordinates: string;
}

const CLASS_LABELS: Record<string, string> = {
  GPZ_110_SN: "GPZ 110 kV/SN",
  NODE_220_400: "Węzeł PSE 220/400 kV",
  UNKNOWN_VOLTAGE: "Stacja, nieznane napięcie",
};

const STATION_CLASS_LABELS: Record<string, string> = {
  operator_gpz: "stacja OSD/PSE",
  generator: "stacja wytwórcy (farma, elektrownia)",
  customer: "stacja odbiorcy (nie OSD)",
  unknown: "właściciel nieustalony",
};

const CLASS_SOURCE_LABELS: Record<string, string> = {
  osm_operator_tag: "tag operatora w OSM",
  osm_substation_tag: "tag substation w OSM",
  name_pattern: "wzorzec nazwy",
  operator_list: "lista OSD",
  manual: "ręcznie (decyzja właściciela)",
};

const DSO_LABELS: Record<string, string> = {
  enea: "Enea Operator",
  energa: "Energa-Operator",
  tauron: "Tauron Dystrybucja",
  pge: "PGE Dystrybucja",
  stoen: "Stoen Operator",
  pse: "PSE",
};

const CONFIDENCE_LABELS: Record<string, string> = {
  verified: "zweryfikowane",
  estimated: "szacowane",
  missing: "brak danych",
};

/** Vector tiles flatten arrays: `voltages` may arrive as an array, a JSON string or "{110000,15000}". */
export function parseVoltages(raw: unknown): number[] {
  let items: unknown[] = [];
  if (Array.isArray(raw)) items = raw;
  else if (typeof raw === "string") items = raw.match(/\d+/g) ?? [];
  else if (typeof raw === "number") items = [raw];
  return items.map(Number).filter((v) => Number.isFinite(v) && v > 0);
}

export const formatKv = (volts: number) => `${formatNumber(volts / 1000, 1)}\u00a0kV`;

const text = (value: unknown): string | null => {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
};

/** Tile booleans may arrive as true/"true"/1. */
const truthy = (value: unknown) => value === true || value === "true" || value === 1;

export const formatCoordinates = (lng: number, lat: number) => `${formatNumber(lat, 5)}; ${formatNumber(lng, 5)}`;

export function osmUrl(osmId: number): string {
  return osmId >= WAY_ID_OFFSET
    ? `https://www.openstreetmap.org/way/${osmId - WAY_ID_OFFSET}`
    : `https://www.openstreetmap.org/node/${osmId}`;
}

export const mapsUrl = (lng: number, lat: number) => `https://www.google.com/maps?q=${lat.toFixed(6)},${lng.toFixed(6)}`;
/** Google Maps on the satellite photo, close enough to see halls, yards and car parks (Maps URLs API). */
export const satelliteUrl = (lng: number, lat: number) =>
  `https://www.google.com/maps/@?api=1&map_action=map&center=${lat.toFixed(6)},${lng.toFixed(6)}&zoom=17&basemap=satellite`;

/** "Sprawdź działkę" with the point prefilled; the page looks the parcel up from "lat lon". */
export const parcelCheckUrl = (lng: number, lat: number) =>
  `/sprawdz-dzialke?q=${encodeURIComponent(`${lat.toFixed(5)} ${lng.toFixed(5)}`)}`;

const checkLink = (lng: number, lat: number): PopupLink => ({
  label: "Sprawdź działkę w tym miejscu",
  href: parcelCheckUrl(lng, lat),
  internal: true,
});

function operatorRow(props: TileProps): PopupRow | null {
  const operator = text(props.operator);
  const dso = text(props.dso);
  if (!operator && !dso) return null;
  const parts = [operator ?? DSO_LABELS[dso as string]];
  if (dso && DSO_LABELS[dso] && operator !== DSO_LABELS[dso]) parts.push(`OSD: ${DSO_LABELS[dso]}`);
  if (truthy(props.foreign_operator)) parts.push("obcy operator (możliwy brownfield z własnym przyłączem)");
  return { label: "Operator", value: parts.join(" · ") };
}

/** Whose station it is and what decided it; only 110 kV/SN stations carry a class. */
function stationClassRow(props: TileProps): PopupRow | null {
  const cls = text(props.station_class);
  if (!cls || !STATION_CLASS_LABELS[cls] || text(props.cls) !== "GPZ_110_SN") return null;
  const source = text(props.class_source);
  const parts = [STATION_CLASS_LABELS[cls]];
  if (source) parts.push(`źródło: ${CLASS_SOURCE_LABELS[source] ?? source}`);
  return { label: "Właściciel stacji", value: parts.join(" · ") };
}

function confidenceRow(props: TileProps): PopupRow {
  const confidence = text(props.confidence) ?? "missing";
  return {
    label: "Wiarygodność",
    value: `${CONFIDENCE_LABELS[confidence] ?? confidence} · źródło: OpenStreetMap`,
  };
}

function links(osmId: number | null, lng: number, lat: number): PopupLink[] {
  const out: PopupLink[] = [{ label: "Otwórz w Mapach Google", href: mapsUrl(lng, lat) }];
  if (osmId !== null && Number.isFinite(osmId)) out.push({ label: "Obiekt w OpenStreetMap", href: osmUrl(osmId) });
  out.push(checkLink(lng, lat));
  return out;
}

export function stationPopup(props: TileProps, lng: number, lat: number): PopupModel {
  const cls = text(props.cls) ?? "";
  const voltages = parseVoltages(props.voltages);
  const rows: PopupRow[] = [{ label: "Rodzaj", value: CLASS_LABELS[cls] ?? "Stacja" }];
  if (voltages.length) rows.push({ label: "Napięcia", value: voltages.map(formatKv).join(", ") });
  const operator = operatorRow(props);
  if (operator) rows.push(operator);
  const stationClass = stationClassRow(props);
  if (stationClass) rows.push(stationClass);
  rows.push(confidenceRow(props));
  const wind = Number(props.res_wind_mw);
  const solar = Number(props.res_solar_mw);
  const resKm = Number(props.res_km);
  if (cls === "NODE_220_400" && props.res_wind_mw != null && Number.isFinite(wind) && Number.isFinite(solar)) {
    rows.push({
      label: "OZE w pobliżu",
      value: `wiatr ${formatMW(wind)}, PV ${formatMW(solar)} w promieniu ${formatKm(resKm)} (OSM, szacunek)`,
    });
  }
  const note = text(props.station_note);
  if (cls === "NODE_220_400" && note) rows.push({ label: "Notatka", value: note });
  rows.push({
    label: "Położenie",
    value: "wg OpenStreetMap, nie pomiar geodezyjny",
  });
  const osmId = Number(props.osm_id);
  return {
    title: text(props.name) ?? "Stacja bez nazwy",
    rows,
    links: links(Number.isFinite(osmId) ? osmId : null, lng, lat),
    coordinates: formatCoordinates(lng, lat),
  };
}

/** "1 tor", "2 tory", "5 torów": Polish plural of a line's circuit count. */
function circuitsLabel(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  const word = n === 1 ? "tor" : mod10 >= 2 && mod10 <= 4 && !(mod100 >= 12 && mod100 <= 14) ? "tory" : "torów";
  return `${formatNumber(n, 0)} ${word}`;
}

export function linePopup(props: TileProps, lng: number, lat: number): PopupModel {
  const volts = Number(props.voltage);
  const rows: PopupRow[] = [];
  if (Number.isFinite(volts) && volts > 0) rows.push({ label: "Napięcie", value: formatKv(volts) });
  const circuits = Number(props.circuits);
  if (Number.isFinite(circuits) && circuits > 0) rows.push({ label: "Obwody", value: circuitsLabel(circuits) });
  const cables = Number(props.cables);
  if (Number.isFinite(cables) && cables > 0) rows.push({ label: "Przewody", value: formatNumber(cables, 0) });
  const operator = operatorRow(props);
  if (operator) rows.push(operator);
  rows.push(confidenceRow(props));
  const osmId = Number(props.osm_id);
  const base = Number.isFinite(volts) && volts > 0 ? `Linia ${formatKv(volts)}` : "Linia WN";
  const name = text(props.name);
  const ref = text(props.ref);
  return {
    title: `${base}${name ? ` „${name}”` : ""}${ref ? ` (${ref})` : ""}`,
    rows,
    links: links(Number.isFinite(osmId) ? osmId : null, lng, lat),
    coordinates: formatCoordinates(lng, lat),
  };
}

/** A click on bare map: where it landed, and the way on to a parcel check. */
export function placePopup(lng: number, lat: number): PopupModel {
  return {
    title: "Wybrane miejsce",
    rows: [],
    links: [checkLink(lng, lat), { label: "Otwórz w Mapach Google", href: mapsUrl(lng, lat) }],
    coordinates: formatCoordinates(lng, lat),
  };
}

/** Builds the popup body. Every string from the data goes through `textContent`. */
export function renderPopup(model: PopupModel, isLine = false): HTMLElement {
  const root = document.createElement("div");
  root.className = "dclh-popup";
  root.setAttribute("data-testid", "map-popup");

  const title = document.createElement("strong");
  title.textContent = model.title;
  root.append(title);

  const list = document.createElement("dl");
  for (const row of model.rows) {
    const dt = document.createElement("dt");
    dt.textContent = row.label;
    const dd = document.createElement("dd");
    dd.textContent = row.value;
    list.append(dt, dd);
  }
  root.append(list);

  const coords = document.createElement("div");
  const coordText = document.createElement("span");
  coordText.textContent = `${isLine ? "Klik" : "Współrzędne"}: ${model.coordinates}`;
  const copy = document.createElement("button");
  copy.type = "button";
  copy.textContent = "Kopiuj";
  copy.addEventListener("click", () => {
    void navigator.clipboard?.writeText(model.coordinates).then(
      () => {
        copy.textContent = "Skopiowano";
      },
      () => {
        copy.textContent = "Nie udało się";
      },
    );
  });
  coords.append(coordText, " ", copy);
  root.append(coords);

  for (const link of model.links) {
    const a = document.createElement("a");
    a.href = link.href;
    if (!link.internal) {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    }
    a.textContent = link.label;
    const wrap = document.createElement("div");
    wrap.append(a);
    root.append(wrap);
  }
  return root;
}
