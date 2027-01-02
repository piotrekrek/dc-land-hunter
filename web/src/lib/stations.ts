import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { api, unwrap, type Pse100Rules } from "@/api/client";
import { formatKm, formatMW, formatNumber } from "@/lib/format";
import type { SiteGroup } from "@/lib/sites";

/** Every station with a site in range, best first (the rules come from `pse100` in the scoring config). */
export function useStations() {
  return useQuery({ queryKey: ["stations"], queryFn: () => unwrap(api.GET("/api/stations")) });
}

export const SITES_PAGE = 20;

/** The sites of one station with one kind of verdict, best first, a page at a time. */
export function useStationSites(stationId: number, group: SiteGroup) {
  return useInfiniteQuery({
    queryKey: ["stations", stationId, "sites", group],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/stations/{station_id}/sites", {
          params: { path: { station_id: stationId }, query: { group, limit: SITES_PAGE, offset: pageParam } },
        }),
      ),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, page) => n + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });
}

/** "Stacja elektroenergetyczna 220/110kV „SE Blachownia”" reads "Blachownia": the type and voltage are shown apart. */
export function stationName(name: string | null, stationId: number | null): string {
  if (!name) return `Stacja OSM ${stationId ?? "?"}`;
  const quoted = /[„"“]([^„"“”]+)[”"“]/.exec(name)?.[1];
  const short = (quoted ?? name.replace(/^stacja( elektroenergetyczna)?\s+/i, "").replace(/\d+(\/\d+)*\s*kV/gi, ""))
    .trim()
    .replace(/^SE\s+/, "");
  return short || name;
}

const RANKING_LABEL: Record<Pse100Rules["ranking"][number], string> = {
  promising_sites: "liczba rokujących działek („Warto” i „Warunkowo”)",
  to_verify_ha: "teren działek do weryfikacji",
  two_station_ha: "teren z drugą stacją w zasięgu",
  qualifying_ha: "teren w zasięgu",
  best_score: "punktacja najlepszej działki",
};

const STATION_CLASS_LABEL: Record<Pse100Rules["station_classes"][number], string> = {
  operator_gpz: "stacje operatorskie (PSE)",
  customer: "rozdzielnie odbiorców",
  generator: "rozdzielnie wytwórców",
  unknown: "stacje o nieznanej przynależności",
};

/** The rules of the mode as sentences, each read from the config the API sends (nothing is hard-coded here). */
export function ruleLines(rules: Omit<Pse100Rules, "years_to_power"> & { years_to_power: readonly number[] }): string[] {
  const [yearsFrom = 0, yearsTo = 0] = rules.years_to_power;
  return [
    `Zasięg: tylko stacje 220/400 kV w promieniu ${formatKm(rules.max_km)} od działki.`,
    `Moc: tryb dotyczy działek o szacowanej mocy od ${formatMW(rules.min_mw)}.`,
    rules.voltage_110_qualifies
      ? "Sieć 110 kV też się liczy."
      : "Sama sieć 110 kV nie kwalifikuje.",
    rules.published_capacity_required
      ? "Stacja musi mieć opublikowaną wolną moc."
      : "Brak opublikowanej mocy nie wyklucza stacji (PSE nie publikuje jej dla odbiorów).",
    rules.min_stations > 1
      ? `Niezależność: dwie niezależne stacje PSE 220/400 kV w promieniu ${formatKm(rules.max_km)} od działki (do stacji można się przyłączyć, w linię nie można się wciąć); druga stacja musi leżeć co najmniej ${formatKm(rules.min_station_separation_km)} od pierwszej, bliższe punkty to jedna stacja.${rules.single_station_max_km > 0 ? ` Jedna stacja do ${formatKm(rules.single_station_max_km)} od działki daje najwyżej „Warunkowo”.` : ""}`
      : "Wystarczy jedna stacja PSE 220/400 kV w zasięgu.",
    `Linie wchodzące do stacji (${formatNumber(rules.line_min_voltage_kv, 0)} kV i wyżej, dane OSM) to tylko informacja, szacunek: nie są regułą ani kryterium kolejności.`,
    `Czas: przyłączenie trwa co najmniej ${formatNumber(yearsFrom, 0)}–${formatNumber(yearsTo, 0)} lata, w sieci PSE i OSD.`,
    `Liczą się: ${rules.station_classes.map((c) => STATION_CLASS_LABEL[c]).join(", ")}.`,
    `Kolejność stacji: ${rules.ranking.map((k) => RANKING_LABEL[k]).join(", potem ")}.`,
  ];
}

/** Wind and PV capacity near a station (OSM, an estimate; informational, never a ranking key). */
export function resLine(res: { wind_mw: number; solar_mw: number; radius_km: number }): string {
  return `OZE w promieniu ${formatKm(res.radius_km)} (OSM, szacunek): wiatr ${formatMW(res.wind_mw)}, PV ${formatMW(res.solar_mw)}`;
}

/** The owner's hand note on a station: modernisation year, sections and remark, as one line. */
export function noteLine(notes: {
  modernised_year: number | null;
  sections: string | null;
  note: string | null;
  date: string | null;
}): string {
  return [
    notes.modernised_year != null ? `modernizacja ${notes.modernised_year}` : null,
    notes.sections ? `sekcje: ${notes.sections}` : null,
    notes.note,
  ]
    .filter(Boolean)
    .join(" · ");
}
