import { formatNumber } from "@/lib/format";
import type { SiteDetail } from "@/lib/sites";

const MIN_KM = 0.1;
const MAX_KM = 100;

/** Where a distance sits on the 100 m – 100 km scale, 0–100%. Logarithmic: 200 m and 2 km must both be readable. */
export function scalePosition(km: number): number {
  const clamped = Math.min(MAX_KM, Math.max(MIN_KM, km));
  return (Math.log10(clamped / MIN_KM) / Math.log10(MAX_KM / MIN_KM)) * 100;
}

/** "0,2 km", "9,7 km", "41 km": a straight-line estimate does not need decimals past 10 km. */
export const shortKm = (km: number): string => `${formatNumber(km, km < 10 ? 1 : 0)}\u00a0km`;

export interface Place {
  label: string;
  /** Null: the source has nothing there (GDOŚ data stops at the border). */
  km: number | null;
  /** Shown instead of the distance. */
  note?: string;
  kind: "grid" | "pse" | "access" | "sensitive";
}

export interface PlaceGroup {
  title: string;
  places: Place[];
}

/** The distances of the card on one scale. A fact the site was stored without is left out. */
export function surroundings(site: Pick<SiteDetail, "features" | "nearby_grid">): PlaceGroup[] {
  const { features, nearby_grid: grid } = site;
  const km = (key: string, perKm = 1): number | null => {
    const value = features[key]?.value;
    return typeof value === "number" ? value / perKm : null;
  };
  const row = (label: string, value: number | null | undefined, kind: Place["kind"]): Place[] => (value == null ? [] : [{ label, km: value, kind }]);

  const nature = (
    [
      ["Natura 2000", "dist_natura2000_km"],
      ["Rezerwat przyrody", "dist_nature_reserve_km"],
      ["Park narodowy", "dist_national_park_km"],
      ["Park krajobrazowy", "dist_landscape_park_km"],
    ] as const
  ).map(([label, key]) => ({ label, km: km(key), kind: "sensitive" as const, note: km(key) === 0 ? "teren w obszarze" : undefined }));
  const airport = features.airport_name?.value;

  return [
    {
      title: "Prąd",
      places: [
        ...row("Linia 110 kV", km("dist_line110_km"), "grid"),
        // The current station table first: a site searched before stations had classes stores a customer's station as a GPZ.
        ...row("GPZ operatora", grid?.operator_gpz_km ?? km("dist_gpz110_operator_km"), "grid"),
        ...row("Drugi GPZ operatora", km("dist_second_gpz_km"), "grid"),
        ...row("Stacja zakładowa 110 kV", grid?.customer_station_km, "grid"),
        ...row("Stacja wytwórcy 110 kV", grid?.generator_station_km, "grid"),
        ...row("Stacja 110 kV, właściciel nieznany", grid?.unknown_station_km, "grid"),
        ...row("Stacja PSE 220/400 kV", grid?.pse_km ?? km("dist_node_220_400_km"), "pse"),
        ...row("Druga stacja PSE", grid?.pse_second_km, "pse"),
      ].sort((a, b) => a.km! - b.km!),
    },
    {
      title: "Dojazd i łącza",
      places: [
        ...row("Droga publiczna", km("dist_public_road_m", 1000), "access"),
        ...row("Węzeł telekomunikacyjny", km("dist_telecom_node_km"), "access"),
        ...row("Linia kolejowa", km("dist_rail_km"), "access"),
        ...row("Duże miasto", km("dist_big_city_km"), "access"),
        ...row(typeof airport === "string" ? `Lotnisko ${airport}` : "Lotnisko", km("dist_airport_km"), "access"),
      ],
    },
    {
      title: "Ludzie i przyroda",
      places: [
        ...row("Zabudowa mieszkaniowa", km("residential_min_m", 1000), "sensitive"),
        ...(nature.some((n) => n.km !== null) ? nature : []),
      ],
    },
  ].filter((g) => g.places.length > 0);
}
