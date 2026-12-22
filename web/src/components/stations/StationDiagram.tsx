import type { StationRow, StationSite } from "@/api/client";
import { formatKm } from "@/lib/format";
import type { SiteGroup } from "@/lib/sites";
import { stationName } from "@/lib/stations";

const SIZE = 520;
const C = SIZE / 2;
const RADIUS = 236; // of the range circle; the margin holds sites whose edge is in range but whose centre is not
const KM_PER_DEG_LAT = 111.2;

const DOT: Record<SiteGroup, string> = { promising: "fill-promising", manual: "fill-muted-foreground", red: "fill-bad" };

/** The station in the middle, north up, with its sites and their second stations at their real bearing and distance. */
export function StationDiagram({
  station,
  sites,
  group,
  maxKm,
  active,
  onActive,
}: {
  station: StationRow;
  sites: StationSite[];
  group: SiteGroup;
  maxKm: number;
  active: string | null;
  onActive: (siteId: string | null) => void;
}) {
  const scale = RADIUS / maxKm;
  const kmPerDegLon = KM_PER_DEG_LAT * Math.cos((station.lat * Math.PI) / 180);
  const at = (lat: number, lon: number) => ({
    x: C + (lon - station.lon) * kmPerDegLon * scale,
    y: C - (lat - station.lat) * KM_PER_DEG_LAT * scale,
  });

  const seconds = new Map<number, { name: string; x: number; y: number }>();
  for (const s of sites) {
    if (!s.two_stations || s.second_station_id == null || s.second_station_lat == null || s.second_station_lon == null) continue;
    const p = at(s.second_station_lat, s.second_station_lon);
    // A second station can lie up to twice the range away from this one: then it is only named in the list.
    if (Math.hypot(p.x - C, p.y - C) <= RADIUS) seconds.set(s.second_station_id, { name: stationName(s.second_station_name, s.second_station_id), ...p });
  }
  // Large sites first, so that a small one beside them stays visible; the active one on top.
  const dots = [...sites].sort((a, b) => Number(a.site_id === active) - Number(b.site_id === active) || b.area_ha - a.area_ha);

  return (
    <figure data-testid="station-diagram">
      <svg
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        className="mx-auto block w-full max-w-[520px]"
        role="img"
        aria-label={`Położenie działek i drugich stacji w promieniu ${formatKm(maxKm)} od stacji ${stationName(station.name, station.station_id)}`}
      >
        <circle cx={C} cy={C} r={RADIUS} className="fill-range stroke-accent" strokeWidth={1.5} />
        <circle cx={C} cy={C} r={RADIUS / 2} className="fill-range-near stroke-muted-foreground" strokeOpacity={0.5} strokeDasharray="3 4" />
        {[1, 0.5].map((part) => (
          <text key={part} x={C} y={C + RADIUS * part - 9} textAnchor="middle" className="fill-muted-foreground text-[19px] xl:text-[13px]">
            {formatKm(maxKm * part)}
          </text>
        ))}
        {[...seconds].map(([id, p]) => (
          <line key={id} x1={C} y1={C} x2={p.x} y2={p.y} className="stroke-accent" strokeWidth={1.3} strokeDasharray="5 4" />
        ))}
        {dots.map((s) => {
          const p = at(s.lat, s.lon);
          return (
            <circle
              key={s.site_id}
              cx={p.x}
              cy={p.y}
              r={Math.min(5 + Math.sqrt(s.area_ha) * 0.75, 22)}
              className={`${DOT[group]} ${s.site_id === active ? "stroke-foreground" : "stroke-surface"}`}
              fillOpacity={s.site_id === active ? 1 : 0.85}
              strokeWidth={s.site_id === active ? 3 : 1.5}
              onMouseEnter={() => onActive(s.site_id)}
              onMouseLeave={() => onActive(null)}
            />
          );
        })}
        <rect x={C - 8} y={C - 8} width={16} height={16} className="fill-accent stroke-surface" strokeWidth={2} />
        {[...seconds].map(([id, p]) => (
          <g key={id}>
            <rect x={p.x - 6} y={p.y - 6} width={12} height={12} className="fill-surface stroke-accent" strokeWidth={2.5} />
            <text
              x={Math.min(Math.max(p.x, 80), SIZE - 80)}
              y={p.y + 24}
              textAnchor="middle"
              className="fill-foreground stroke-range text-[19px] font-medium xl:text-[13px]"
              strokeWidth={4}
              paintOrder="stroke"
            >
              {p.name}
            </text>
          </g>
        ))}
      </svg>
      <figcaption className="mt-2 text-center text-sm text-muted-foreground">
        Wielkość koła to powierzchnia działki. Kwadraty to stacje PSE.
      </figcaption>
    </figure>
  );
}
